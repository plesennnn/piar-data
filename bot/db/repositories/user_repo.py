from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.user import User


class UserRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, user_id: int) -> User | None:
        result = await self.session.execute(select(User).where(User.user_id == user_id))
        return result.scalar_one_or_none()

    async def get_by_username(self, username: str) -> User | None:
        uname = username.strip().lstrip("@").lower()
        result = await self.session.execute(
            select(User).where(User.username.is_not(None), User.username == uname)
        )
        return result.scalar_one_or_none()

    async def get_or_create(
        self,
        user_id: int,
        username: str | None = None,
        referrer_id: int | None = None,
    ) -> tuple[User, bool]:
        user = await self.get(user_id)
        if user:
            if username and user.username != username:
                user.username = username
            return user, False

        user = User(
            user_id=user_id,
            username=username,
            referrer_id=referrer_id,
        )
        self.session.add(user)
        await self.session.flush()
        return user, True

    async def accept_tos(self, user_id: int) -> None:
        await self.session.execute(
            update(User)
            .where(User.user_id == user_id)
            .values(tos_accepted_at=datetime.now(timezone.utc))
        )

    async def update_balance(self, user_id: int, delta: Decimal) -> User:
        user = await self.get(user_id)
        if user is None:
            raise ValueError(f"User {user_id} not found")
        user.balance += delta
        await self.session.flush()
        return user

    async def freeze(self, user_id: int, amount: Decimal) -> User:
        user = await self.get(user_id)
        if user is None:
            raise ValueError(f"User {user_id} not found")
        if user.balance < amount:
            raise ValueError("Insufficient balance")
        user.balance -= amount
        user.frozen_balance += amount
        await self.session.flush()
        return user

    async def unfreeze(self, user_id: int, amount: Decimal) -> User:
        user = await self.get(user_id)
        if user is None:
            raise ValueError(f"User {user_id} not found")
        if user.frozen_balance < amount:
            raise ValueError("Insufficient frozen balance")
        user.frozen_balance -= amount
        user.balance += amount
        await self.session.flush()
        return user

    async def release_frozen(self, user_id: int, amount: Decimal) -> User:
        """Списать из замороженных (при завершении сделки — деньги уходят продавцу)."""
        user = await self.get(user_id)
        if user is None:
            raise ValueError(f"User {user_id} not found")
        if user.frozen_balance < amount:
            raise ValueError("Insufficient frozen balance")
        user.frozen_balance -= amount
        await self.session.flush()
        return user

    async def increment_deals(self, user_id: int) -> None:
        await self.session.execute(
            update(User)
            .where(User.user_id == user_id)
            .values(completed_deals=User.completed_deals + 1)
        )

    async def increment_disputes(self, user_id: int) -> None:
        await self.session.execute(
            update(User)
            .where(User.user_id == user_id)
            .values(dispute_count=User.dispute_count + 1)
        )

    async def set_pro(self, user_id: int, until: datetime) -> None:
        await self.session.execute(
            update(User)
            .where(User.user_id == user_id)
            .values(is_pro=True, pro_until=until)
        )

    async def ban_user(
        self, user_id: int, until: datetime | None = None, permanent: bool = False
    ) -> None:
        values: dict = {}
        if permanent:
            values["is_banned_permanent"] = True
        else:
            values["ban_until"] = until
        await self.session.execute(
            update(User).where(User.user_id == user_id).values(**values)
        )

    async def unban_user(self, user_id: int) -> None:
        await self.session.execute(
            update(User)
            .where(User.user_id == user_id)
            .values(is_banned_permanent=False, ban_until=None)
        )
