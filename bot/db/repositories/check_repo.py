import secrets
import string
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.check import Check, CheckActivation
from bot.utils.constants import CHECK_CODE_LENGTH


class CheckRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, check_id: int, for_update: bool = False) -> Check | None:
        query = select(Check).where(Check.check_id == check_id)
        if for_update:
            query = query.with_for_update()
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_by_code(self, code: str, for_update: bool = False) -> Check | None:
        query = select(Check).where(Check.code == code.upper())
        if for_update:
            query = query.with_for_update()
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def list_by_creator(self, creator_id: int, limit: int = 20) -> list[Check]:
        result = await self.session.execute(
            select(Check)
            .where(Check.creator_id == creator_id)
            .order_by(Check.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def generate_unique_code(self, length: int = CHECK_CODE_LENGTH) -> str:
        alphabet = string.ascii_uppercase + string.digits
        for _ in range(30):
            code = "".join(secrets.choice(alphabet) for _ in range(length))
            existing = await self.get_by_code(code)
            if not existing:
                return code
        raise ValueError("Не удалось сгенерировать уникальный код чека")

    async def create(
        self,
        creator_id: int,
        amount_per_activation: Decimal,
        max_activations: int,
        commission_paid: Decimal,
        description: str | None = None,
        expires_at: datetime | None = None,
    ) -> Check:
        check = Check(
            creator_id=creator_id,
            code=await self.generate_unique_code(),
            amount_per_activation=amount_per_activation,
            max_activations=max_activations,
            commission_paid=commission_paid,
            description=description,
            expires_at=expires_at,
            is_active=True,
            used_activations=0,
        )
        self.session.add(check)
        await self.session.flush()
        return check

    async def has_activation(self, check_id: int, user_id: int) -> bool:
        result = await self.session.execute(
            select(CheckActivation.activation_id).where(
                CheckActivation.check_id == check_id,
                CheckActivation.user_id == user_id,
            )
        )
        return result.scalar_one_or_none() is not None

    async def create_activation(
        self,
        check_id: int,
        user_id: int,
        amount_received: Decimal,
    ) -> CheckActivation:
        activation = CheckActivation(
            check_id=check_id,
            user_id=user_id,
            amount_received=amount_received,
        )
        self.session.add(activation)
        await self.session.flush()
        return activation

    async def increment_used(self, check_id: int) -> Check | None:
        check = await self.get(check_id, for_update=True)
        if not check:
            return None
        check.used_activations += 1
        if check.used_activations >= check.max_activations:
            check.is_active = False
        await self.session.flush()
        return check

    async def cancel(self, check_id: int) -> Decimal:
        check = await self.get(check_id, for_update=True)
        if not check:
            raise ValueError("Чек не найден")
        if not check.is_active:
            raise ValueError("Чек уже неактивен")

        check.is_active = False
        check.cancelled_at = datetime.now(timezone.utc)
        remaining = check.max_activations - check.used_activations
        if remaining < 0:
            remaining = 0
        await self.session.flush()
        return check.amount_per_activation * remaining

    async def deactivate_if_expired(self, check_id: int) -> None:
        check = await self.get(check_id, for_update=True)
        if not check:
            return
        if check.expires_at and check.expires_at <= datetime.now(timezone.utc):
            check.is_active = False
            await self.session.flush()
