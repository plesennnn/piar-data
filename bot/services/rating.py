from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.deal import Deal, DealStatus
from bot.db.models.review import Review
from bot.db.models.service import Service
from bot.db.repositories.project_repo import ProjectRepo


class RatingService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.projects = ProjectRepo(session)

    async def recalc_project(self, project_id: int) -> tuple[Decimal, int]:
        avg_raw, _count_raw = (
            await self.session.execute(
                select(
                    func.coalesce(func.avg(Review.rating), 0),
                    func.count(Review.review_id),
                ).where(Review.target_project_id == project_id)
            )
        ).one()

        total_deals_raw = (
            await self.session.execute(
                select(func.count(Deal.deal_id))
                .select_from(Deal)
                .join(Service, Service.service_id == Deal.service_id)
                .where(
                    Service.project_id == project_id,
                    Deal.status == DealStatus.COMPLETED,
                )
            )
        ).scalar_one()

        avg_rating = Decimal(str(avg_raw or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_deals = int(total_deals_raw or 0)

        await self.projects.update_field(
            project_id,
            avg_rating=avg_rating,
            total_deals=total_deals,
        )
        return avg_rating, total_deals
