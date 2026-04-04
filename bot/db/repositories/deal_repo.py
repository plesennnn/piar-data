from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from bot.db.models.deal import Deal, DealStatus, PaymentMethod
from bot.db.models.service import Service
from bot.utils.constants import DEAL_DELIVERY_CONFIRM_TIMEOUT_HOURS, DEAL_PENDING_TIMEOUT_HOURS


class DealRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, deal_id: int) -> Deal | None:
        result = await self.session.execute(
            select(Deal)
            .options(selectinload(Deal.service))
            .where(Deal.deal_id == deal_id)
        )
        return result.scalar_one_or_none()

    async def create(
        self,
        buyer_id: int,
        seller_id: int,
        service_id: int,
        amount: Decimal,
        payment_method: PaymentMethod,
    ) -> Deal:
        deal = Deal(
            buyer_id=buyer_id,
            seller_id=seller_id,
            service_id=service_id,
            status=DealStatus.PENDING,
            amount=amount,
            commission=Decimal("0"),
            payment_method=payment_method,
            evidence_links=[],
        )
        self.session.add(deal)
        await self.session.flush()
        return deal

    async def list_by_user(self, user_id: int, limit: int = 20) -> list[Deal]:
        result = await self.session.execute(
            select(Deal)
            .options(selectinload(Deal.service))
            .where(or_(Deal.buyer_id == user_id, Deal.seller_id == user_id))
            .order_by(Deal.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_vp_by_user(
        self,
        user_id: int,
        role: str = "all",
        limit: int = 20,
    ) -> list[Deal]:
        query = (
            select(Deal)
            .join(Service, Service.service_id == Deal.service_id)
            .options(selectinload(Deal.service))
            .where(Service.vp_type.is_not(None))
        )

        if role == "incoming":
            query = query.where(Deal.seller_id == user_id)
        elif role == "outgoing":
            query = query.where(Deal.buyer_id == user_id)
        else:
            query = query.where(or_(Deal.buyer_id == user_id, Deal.seller_id == user_id))

        query = query.order_by(Deal.created_at.desc()).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def list_disputed(
        self,
        limit: int = 50,
        user_id: int | None = None,
    ) -> list[Deal]:
        query = (
            select(Deal)
            .options(selectinload(Deal.service))
            .where(Deal.status == DealStatus.DISPUTED)
        )
        if user_id is not None:
            query = query.where(or_(Deal.buyer_id == user_id, Deal.seller_id == user_id))
        query = query.order_by(Deal.dispute_opened_at.desc(), Deal.created_at.desc()).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def set_status(
        self,
        deal_id: int,
        status: DealStatus,
        **extra_fields,
    ) -> None:
        values = {"status": status, **extra_fields}
        await self.session.execute(
            update(Deal)
            .where(Deal.deal_id == deal_id)
            .values(**values)
        )

    async def mark_accepted(
        self,
        deal_id: int,
        commission: Decimal,
        deadline_at: datetime,
    ) -> None:
        await self.set_status(
            deal_id,
            DealStatus.ACCEPTED,
            accepted_at=datetime.now(timezone.utc),
            deadline_at=deadline_at,
            commission=commission,
        )

    async def mark_in_progress(self, deal_id: int) -> None:
        await self.set_status(deal_id, DealStatus.IN_PROGRESS)

    async def mark_delivered(self, deal_id: int, evidence_links: list[str]) -> None:
        await self.set_status(
            deal_id,
            DealStatus.DELIVERED,
            delivered_at=datetime.now(timezone.utc),
            evidence_links=evidence_links,
        )

    async def mark_completed(self, deal_id: int) -> None:
        await self.set_status(
            deal_id,
            DealStatus.COMPLETED,
            completed_at=datetime.now(timezone.utc),
        )

    async def mark_disputed(self, deal_id: int) -> None:
        await self.set_status(
            deal_id,
            DealStatus.DISPUTED,
            dispute_opened_at=datetime.now(timezone.utc),
        )

    async def list_pending_expired(self, now: datetime | None = None) -> list[Deal]:
        now = now or datetime.now(timezone.utc)
        threshold = now - timedelta(hours=DEAL_PENDING_TIMEOUT_HOURS)
        result = await self.session.execute(
            select(Deal)
            .options(selectinload(Deal.service))
            .where(
                Deal.status == DealStatus.PENDING,
                Deal.created_at <= threshold,
            )
        )
        return list(result.scalars().all())

    async def list_overdue_execution(self, now: datetime | None = None) -> list[Deal]:
        now = now or datetime.now(timezone.utc)
        result = await self.session.execute(
            select(Deal)
            .options(selectinload(Deal.service))
            .where(
                Deal.status.in_([DealStatus.ACCEPTED, DealStatus.IN_PROGRESS]),
                Deal.deadline_at.is_not(None),
                Deal.deadline_at <= now,
            )
        )
        return list(result.scalars().all())

    async def list_delivered_autocomplete(self, now: datetime | None = None) -> list[Deal]:
        now = now or datetime.now(timezone.utc)
        threshold = now - timedelta(hours=DEAL_DELIVERY_CONFIRM_TIMEOUT_HOURS)
        result = await self.session.execute(
            select(Deal)
            .options(selectinload(Deal.service))
            .where(
                Deal.status == DealStatus.DELIVERED,
                Deal.delivered_at.is_not(None),
                Deal.delivered_at <= threshold,
            )
        )
        return list(result.scalars().all())

    async def list_deadline_soon(
        self,
        now: datetime | None = None,
        hours: int = 6,
    ) -> list[Deal]:
        now = now or datetime.now(timezone.utc)
        upper = now + timedelta(hours=hours)
        result = await self.session.execute(
            select(Deal)
            .options(selectinload(Deal.service))
            .where(
                Deal.status.in_([DealStatus.ACCEPTED, DealStatus.IN_PROGRESS]),
                Deal.deadline_at.is_not(None),
                Deal.deadline_at > now,
                Deal.deadline_at <= upper,
            )
        )
        return list(result.scalars().all())

    async def count_created_by_buyer_since(self, buyer_id: int, since: datetime) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Deal)
            .where(
                Deal.buyer_id == buyer_id,
                Deal.created_at >= since,
            )
        )
        return int(result.scalar_one() or 0)

    async def count_user_activity_since(self, user_id: int, since: datetime) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Deal)
            .where(
                Deal.created_at >= since,
                or_(Deal.buyer_id == user_id, Deal.seller_id == user_id),
            )
        )
        return int(result.scalar_one() or 0)

    async def count_disputes_opened_against_seller_since(
        self,
        seller_id: int,
        since: datetime,
    ) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Deal)
            .where(
                Deal.seller_id == seller_id,
                Deal.dispute_opened_at.is_not(None),
                Deal.dispute_opened_at >= since,
            )
        )
        return int(result.scalar_one() or 0)

    async def get_seller_dispute_resolution_stats(self, user_id: int) -> tuple[int, int]:
        result = await self.session.execute(
            select(
                func.count(Deal.deal_id),
                func.coalesce(
                    func.sum(case((Deal.status == DealStatus.REFUNDED, 1), else_=0)),
                    0,
                ),
            )
            .where(
                Deal.seller_id == user_id,
                Deal.dispute_opened_at.is_not(None),
                Deal.status.in_([DealStatus.REFUNDED, DealStatus.COMPLETED]),
            )
        )
        resolved_raw, lost_raw = result.one()
        return int(resolved_raw or 0), int(lost_raw or 0)

    async def count_recent_lost_disputes_streak(self, seller_id: int, limit: int = 20) -> int:
        result = await self.session.execute(
            select(Deal.status)
            .where(
                Deal.seller_id == seller_id,
                Deal.dispute_opened_at.is_not(None),
                Deal.status.in_([DealStatus.REFUNDED, DealStatus.COMPLETED]),
            )
            .order_by(Deal.completed_at.desc().nulls_last(), Deal.created_at.desc())
            .limit(limit)
        )
        statuses = list(result.scalars().all())
        streak = 0
        for status in statuses:
            if status == DealStatus.REFUNDED:
                streak += 1
                continue
            break
        return streak
