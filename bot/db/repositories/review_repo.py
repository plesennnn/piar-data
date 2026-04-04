from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.deal import Deal, DealStatus
from bot.db.models.review import Review
from bot.db.models.service import Service


class ReviewRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_deal(self, deal_id: int) -> Review | None:
        result = await self.session.execute(
            select(Review).where(Review.deal_id == deal_id)
        )
        return result.scalar_one_or_none()

    async def create(
        self,
        deal_id: int,
        reviewer_id: int,
        target_project_id: int,
        rating: int,
        comment: str | None = None,
    ) -> Review:
        review = Review(
            deal_id=deal_id,
            reviewer_id=reviewer_id,
            target_project_id=target_project_id,
            rating=rating,
            comment=comment,
        )
        self.session.add(review)
        await self.session.flush()
        return review

    async def list_by_project(self, project_id: int, limit: int = 30) -> list[Review]:
        result = await self.session.execute(
            select(Review)
            .where(Review.target_project_id == project_id)
            .order_by(Review.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_pending_deals_for_review(
        self,
        buyer_id: int,
        limit: int = 20,
    ) -> list[tuple[Deal, int, str]]:
        result = await self.session.execute(
            select(Deal, Service.project_id, Service.title)
            .join(Service, Service.service_id == Deal.service_id)
            .outerjoin(Review, Review.deal_id == Deal.deal_id)
            .where(
                Deal.buyer_id == buyer_id,
                Deal.status == DealStatus.COMPLETED,
                Review.review_id.is_(None),
            )
            .order_by(Deal.completed_at.desc().nulls_last(), Deal.created_at.desc())
            .limit(limit)
        )
        return [(row[0], int(row[1]), str(row[2])) for row in result.all()]

    async def get_review_context_for_buyer(
        self,
        deal_id: int,
        buyer_id: int,
    ) -> tuple[Deal, int] | None:
        result = await self.session.execute(
            select(Deal, Service.project_id)
            .join(Service, Service.service_id == Deal.service_id)
            .outerjoin(Review, Review.deal_id == Deal.deal_id)
            .where(
                Deal.deal_id == deal_id,
                Deal.buyer_id == buyer_id,
                Deal.status == DealStatus.COMPLETED,
                Review.review_id.is_(None),
            )
            .limit(1)
        )
        row = result.one_or_none()
        if not row:
            return None
        return row[0], int(row[1])
