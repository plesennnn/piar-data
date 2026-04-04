import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.wallet import TransactionType
from bot.db.repositories.check_repo import CheckRepo
from bot.db.repositories.user_repo import UserRepo
from bot.db.repositories.wallet_repo import WalletRepo
from bot.utils.constants import MIN_ACCOUNT_AGE_FOR_CHECK_HOURS
from bot.utils.validators import validate_check_code

CHECK_CODE_RE = re.compile(r"^[A-Za-z0-9]{8}$")
DEEPLINK_RE = re.compile(r"check_([A-Za-z0-9]{8})", re.IGNORECASE)


@dataclass(slots=True)
class CheckActivationResult:
    check_id: int
    check_code: str
    amount: Decimal
    creator_id: int
    activator_id: int
    activator_username: str | None
    used_activations: int
    max_activations: int


def extract_check_code(raw_text: str) -> str | None:
    text = raw_text.strip()
    if not text:
        return None

    if text.startswith("/start "):
        text = text.split(maxsplit=1)[1].strip()

    if text.startswith("check_"):
        text = text[6:]

    if text.startswith("https://t.me/") or text.startswith("http://t.me/"):
        match = DEEPLINK_RE.search(text)
        if not match:
            return None
        text = match.group(1)

    if not CHECK_CODE_RE.fullmatch(text):
        return None
    code = text.upper()
    return code if validate_check_code(code) else None


def calc_check_create_cost(
    amount_per_activation: Decimal,
    max_activations: int,
) -> tuple[Decimal, Decimal, Decimal]:
    base_total = amount_per_activation * Decimal(max_activations)
    commission = base_total * settings.check_commission
    debit_total = base_total + commission
    return base_total, commission, debit_total


async def activate_check_by_code(
    session: AsyncSession,
    user_id: int,
    username: str | None,
    code: str,
) -> CheckActivationResult:
    users = UserRepo(session)
    checks = CheckRepo(session)
    wallet = WalletRepo(session)

    user, _ = await users.get_or_create(user_id=user_id, username=username)
    check = await checks.get_by_code(code, for_update=True)
    if not check:
        raise ValueError("Чек не найден.")

    now = datetime.now(timezone.utc)
    if check.expires_at and check.expires_at <= now:
        check.is_active = False
        raise ValueError("Срок действия чека истёк.")
    if not check.is_active:
        raise ValueError("Чек неактивен.")
    if check.used_activations >= check.max_activations:
        check.is_active = False
        raise ValueError("Лимит активаций этого чека исчерпан.")

    user_created_at = user.created_at
    if user_created_at.tzinfo is None:
        user_created_at = user_created_at.replace(tzinfo=timezone.utc)
    min_created_at = now - timedelta(hours=MIN_ACCOUNT_AGE_FOR_CHECK_HOURS)
    if user_created_at > min_created_at:
        raise ValueError("Аккаунт должен быть старше 24 часов для активации чеков.")

    if await checks.has_activation(check.check_id, user.user_id):
        raise ValueError("Этот чек уже активирован с вашего аккаунта.")

    amount = check.amount_per_activation
    balance_before = user.balance
    await users.update_balance(user.user_id, amount)
    await checks.create_activation(
        check_id=check.check_id,
        user_id=user.user_id,
        amount_received=amount,
    )
    updated_check = await checks.increment_used(check.check_id)
    if not updated_check:
        raise ValueError("Чек не найден.")
    await wallet.create_tx(
        user_id=user.user_id,
        tx_type=TransactionType.CHECK_ACTIVATE,
        amount=amount,
        balance_before=balance_before,
        balance_after=balance_before + amount,
        related_check_id=check.check_id,
        note=f"Активация чека {check.code}",
    )
    return CheckActivationResult(
        check_id=check.check_id,
        check_code=check.code,
        amount=amount,
        creator_id=check.creator_id,
        activator_id=user.user_id,
        activator_username=user.username,
        used_activations=updated_check.used_activations,
        max_activations=updated_check.max_activations,
    )
