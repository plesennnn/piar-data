from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.repositories.deal_repo import DealRepo
from bot.db.repositories.user_repo import UserRepo
from bot.db.repositories.wallet_repo import WalletRepo
from bot.utils.constants import (
    AUTO_PAUSE_HOURS,
    DISPUTES_FOR_AUTO_PAUSE,
    DISPUTES_WINDOW_DAYS,
    LOST_DISPUTES_FOR_FREEZE,
    MAX_DEALS_PER_HOUR,
    RISK_LOW_MAX_AMOUNT,
    RISK_LOW_MAX_DEALS,
    RISK_LOW_MAX_DEALS_PER_DAY,
    RISK_MEDIUM_MAX_DEALS,
    WITHDRAWAL_MANUAL_CHECK_AMOUNT,
)


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    ELEVATED = "elevated"
    HIGH = "high"
    BLOCKED = "blocked"


@dataclass(slots=True)
class RiskAssessment:
    risk_level: RiskLevel
    completed_deals: int
    dispute_count: int
    disputed_resolved: int
    disputed_lost: int
    disputed_loss_rate: Decimal
    intake_paused: bool


@dataclass(slots=True)
class AntifrodDecision:
    allowed: bool
    risk_level: RiskLevel
    message: str
    requires_manual_review: bool = False
    flags: list[str] = field(default_factory=list)


class AntifrodService:
    _redis: Redis | None = None
    _manual_review_limit = Decimal("1000")

    def __init__(self, session: AsyncSession):
        self.session = session
        self.users = UserRepo(session)
        self.deals = DealRepo(session)
        self.wallet = WalletRepo(session)

    @classmethod
    def _redis_client(cls) -> Redis:
        if cls._redis is None:
            cls._redis = Redis.from_url(settings.redis_url, decode_responses=True)
        return cls._redis

    @staticmethod
    def _pause_key(user_id: int) -> str:
        return f"antifrod:intake_pause:{user_id}"

    @staticmethod
    def _freeze_key(user_id: int) -> str:
        return f"antifrod:intake_freeze:{user_id}"

    async def _is_intake_paused(self, user_id: int) -> bool:
        redis = self._redis_client()
        return bool(
            await redis.exists(self._pause_key(user_id))
            or await redis.exists(self._freeze_key(user_id))
        )

    async def _auto_apply_intake_locks(self, user_id: int) -> None:
        redis = self._redis_client()
        now = datetime.now(timezone.utc)

        disputes_since = now - timedelta(days=DISPUTES_WINDOW_DAYS)
        disputes_7d = await self.deals.count_disputes_opened_against_seller_since(
            seller_id=user_id,
            since=disputes_since,
        )
        if disputes_7d >= DISPUTES_FOR_AUTO_PAUSE:
            await redis.set(
                self._pause_key(user_id),
                str(now.isoformat()),
                ex=AUTO_PAUSE_HOURS * 3600,
            )

        lost_streak = await self.deals.count_recent_lost_disputes_streak(seller_id=user_id)
        if lost_streak >= LOST_DISPUTES_FOR_FREEZE:
            await redis.set(self._freeze_key(user_id), "1")

    async def assess_user(self, user_id: int) -> RiskAssessment:
        user = await self.users.get(user_id)
        if user is None:
            user, _ = await self.users.get_or_create(user_id=user_id)

        now = datetime.now(timezone.utc)
        is_banned = bool(
            user.is_banned_permanent
            or (user.ban_until is not None and user.ban_until > now)
        )

        if not is_banned:
            await self._auto_apply_intake_locks(user_id)
        paused = await self._is_intake_paused(user_id)

        resolved, lost = await self.deals.get_seller_dispute_resolution_stats(user_id=user_id)
        loss_rate = Decimal("0")
        if resolved > 0:
            loss_rate = Decimal(lost) / Decimal(resolved)

        completed_deals = max(user.completed_deals or 0, 0)
        disputes = max(user.dispute_count or 0, 0)

        if is_banned:
            risk = RiskLevel.BLOCKED
        elif paused or disputes >= 3:
            risk = RiskLevel.HIGH
        elif disputes >= 1 or loss_rate > Decimal("0.2"):
            risk = RiskLevel.ELEVATED
        elif completed_deals <= RISK_LOW_MAX_DEALS:
            risk = RiskLevel.LOW
        elif completed_deals <= RISK_MEDIUM_MAX_DEALS:
            risk = RiskLevel.MEDIUM
        else:
            risk = RiskLevel.MEDIUM

        return RiskAssessment(
            risk_level=risk,
            completed_deals=completed_deals,
            dispute_count=disputes,
            disputed_resolved=resolved,
            disputed_lost=lost,
            disputed_loss_rate=loss_rate,
            intake_paused=paused,
        )

    async def check_deal_creation(self, buyer_id: int, amount: Decimal) -> AntifrodDecision:
        assessment = await self.assess_user(buyer_id)
        if assessment.risk_level == RiskLevel.BLOCKED:
            return AntifrodDecision(
                allowed=False,
                risk_level=assessment.risk_level,
                message="Ваш аккаунт ограничен. Создание сделок недоступно.",
            )
        if assessment.risk_level == RiskLevel.HIGH:
            return AntifrodDecision(
                allowed=False,
                risk_level=assessment.risk_level,
                message="Для аккаунта временно заморожено создание новых заявок.",
            )

        now = datetime.now(timezone.utc)
        recent_hour = await self.deals.count_user_activity_since(
            user_id=buyer_id,
            since=now - timedelta(hours=1),
        )
        if recent_hour >= MAX_DEALS_PER_HOUR:
            redis = self._redis_client()
            await redis.set(
                self._pause_key(buyer_id),
                str(now.isoformat()),
                ex=AUTO_PAUSE_HOURS * 3600,
            )
            return AntifrodDecision(
                allowed=False,
                risk_level=RiskLevel.HIGH,
                message="Слишком много сделок за короткое время. Попробуйте позже.",
                flags=["deal_rate_spike"],
            )

        if assessment.risk_level == RiskLevel.LOW:
            if amount > RISK_LOW_MAX_AMOUNT:
                return AntifrodDecision(
                    allowed=False,
                    risk_level=assessment.risk_level,
                    message=(
                        "Для новых аккаунтов доступна сумма сделки до "
                        f"{settings.coin_name} {RISK_LOW_MAX_AMOUNT}."
                    ),
                )
            today_count = await self.deals.count_created_by_buyer_since(
                buyer_id=buyer_id,
                since=now - timedelta(days=1),
            )
            if today_count >= RISK_LOW_MAX_DEALS_PER_DAY:
                return AntifrodDecision(
                    allowed=False,
                    risk_level=assessment.risk_level,
                    message="Достигнут лимит сделок за 24 часа для нового аккаунта.",
                )

        if assessment.risk_level == RiskLevel.ELEVATED and amount > self._manual_review_limit:
            return AntifrodDecision(
                allowed=False,
                risk_level=assessment.risk_level,
                requires_manual_review=True,
                message=(
                    "Для вашего уровня риска сделки выше 1000 ADcoin проходят только "
                    "после ручной проверки администратора."
                ),
            )

        return AntifrodDecision(
            allowed=True,
            risk_level=assessment.risk_level,
            message="ok",
        )

    async def check_seller_intake(self, seller_id: int) -> AntifrodDecision:
        assessment = await self.assess_user(seller_id)
        if assessment.risk_level == RiskLevel.BLOCKED:
            return AntifrodDecision(
                allowed=False,
                risk_level=assessment.risk_level,
                message="Продавец временно недоступен для новых сделок.",
            )
        if assessment.risk_level == RiskLevel.HIGH:
            return AntifrodDecision(
                allowed=False,
                risk_level=assessment.risk_level,
                message="У продавца временно заморожен приём заявок.",
            )
        return AntifrodDecision(
            allowed=True,
            risk_level=assessment.risk_level,
            message="ok",
        )

    async def check_withdrawal(self, user_id: int, amount: Decimal) -> AntifrodDecision:
        assessment = await self.assess_user(user_id)
        if assessment.risk_level == RiskLevel.BLOCKED:
            return AntifrodDecision(
                allowed=False,
                risk_level=assessment.risk_level,
                message="Вывод недоступен: аккаунт ограничен.",
            )
        if assessment.risk_level == RiskLevel.HIGH:
            return AntifrodDecision(
                allowed=False,
                risk_level=assessment.risk_level,
                message="Вывод недоступен: аккаунт на ручной проверке.",
            )

        # Вывод проходит через ручное подтверждение админов — разрешаем
        return AntifrodDecision(
            allowed=True,
            risk_level=assessment.risk_level,
            message="ok",
        )
