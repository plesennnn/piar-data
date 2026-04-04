from sqlalchemy import select, delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.favorite import Favorite


class FavoriteRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, user_id: int, project_id: int) -> Favorite | None:
        existing = await self.get(user_id, project_id)
        if existing:
            return None
        fav = Favorite(user_id=user_id, project_id=project_id)
        self.session.add(fav)
        await self.session.flush()
        return fav

    async def remove(self, user_id: int, project_id: int) -> bool:
        result = await self.session.execute(
            delete(Favorite).where(
                Favorite.user_id == user_id,
                Favorite.project_id == project_id,
            )
        )
        return result.rowcount > 0

    async def get(self, user_id: int, project_id: int) -> Favorite | None:
        result = await self.session.execute(
            select(Favorite).where(
                Favorite.user_id == user_id,
                Favorite.project_id == project_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_by_user(self, user_id: int) -> list[Favorite]:
        result = await self.session.execute(
            select(Favorite)
            .where(Favorite.user_id == user_id)
            .order_by(Favorite.created_at.desc())
        )
        return list(result.scalars().all())

    async def count_by_user(self, user_id: int) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(Favorite).where(Favorite.user_id == user_id)
        )
        return result.scalar_one()

    async def is_favorited(self, user_id: int, project_id: int) -> bool:
        return await self.get(user_id, project_id) is not None
