from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Sequence

from sqlalchemy import and_, case, desc, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.project import Project, ProjectType
from bot.db.models.service import Service, VPType
from bot.db.models.user import User
from bot.utils.constants import MAX_SERVICES_PER_PROJECT
from bot.utils.constants import STATS_HIDE_OUTDATED_DAYS


class ServiceRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, service_id: int) -> Service | None:
        result = await self.session.execute(
            select(Service).where(Service.service_id == service_id)
        )
        return result.scalar_one_or_none()

    async def list_by_project(
        self,
        project_id: int,
        active_only: bool = True,
    ) -> list[Service]:
        query = select(Service).where(Service.project_id == project_id)
        if active_only:
            query = query.where(Service.is_active.is_(True))
        query = query.order_by(Service.created_at.desc())

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def list_by_projects(
        self,
        project_ids: Sequence[int],
        active_only: bool = True,
    ) -> list[Service]:
        if not project_ids:
            return []

        query = select(Service).where(Service.project_id.in_(project_ids))
        if active_only:
            query = query.where(Service.is_active.is_(True))
        query = query.order_by(Service.created_at.desc())

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def count_by_project(self, project_id: int) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Service)
            .where(
                Service.project_id == project_id,
                Service.is_active.is_(True),
            )
        )
        return result.scalar_one()

    async def can_create(self, project_id: int) -> bool:
        count = await self.count_by_project(project_id)
        return count < MAX_SERVICES_PER_PROJECT

    async def create(
        self,
        project_id: int,
        title: str,
        description: str,
        price: Decimal,
        payment_methods: list[str],
        deadline_hours: int = 24,
        vp_type: VPType | None = None,
        example_photo_url: str | None = None,
    ) -> Service:
        if not payment_methods:
            raise ValueError("payment_methods must not be empty")

        service = Service(
            project_id=project_id,
            title=title,
            description=description,
            price=price,
            payment_methods=payment_methods,
            deadline_hours=deadline_hours,
            vp_type=vp_type,
            example_photo_url=example_photo_url,
        )
        self.session.add(service)
        await self.session.flush()
        return service

    async def update_field(self, service_id: int, **kwargs) -> None:
        await self.session.execute(
            update(Service).where(Service.service_id == service_id).values(**kwargs)
        )

    async def deactivate(self, service_id: int) -> None:
        await self.update_field(service_id, is_active=False)

    async def activate(self, service_id: int) -> None:
        await self.update_field(service_id, is_active=True)

    async def count_catalog(self, filters: dict) -> int:
        conditions = self._build_catalog_conditions(filters)
        query = (
            select(func.count(Service.service_id))
            .select_from(Service)
            .join(Project, Project.project_id == Service.project_id)
            .join(User, User.user_id == Project.owner_id)
            .where(*conditions)
        )
        result = await self.session.execute(query)
        return result.scalar_one()

    async def list_catalog(
        self,
        filters: dict,
        sort: str,
        page: int,
        page_size: int,
    ) -> list[tuple[Service, Project, User]]:
        page = max(page, 1)
        page_size = max(page_size, 1)

        conditions = self._build_catalog_conditions(filters)
        query = (
            select(Service, Project, User)
            .join(Project, Project.project_id == Service.project_id)
            .join(User, User.user_id == Project.owner_id)
            .where(*conditions)
        )
        query = self._apply_catalog_sort(query, sort)
        query = query.offset((page - 1) * page_size).limit(page_size)

        result = await self.session.execute(query)
        rows = result.all()
        return [(row[0], row[1], row[2]) for row in rows]

    def _build_catalog_conditions(self, filters: dict) -> list[Any]:
        now = datetime.now(timezone.utc)
        hide_before = now - timedelta(days=STATS_HIDE_OUTDATED_DAYS)

        conditions: list[Any] = [
            Service.is_active.is_(True),
            Project.is_active.is_(True),
            or_(
                Project.stats_updated_at.is_(None),
                Project.stats_updated_at >= hide_before,
            ),
        ]

        raw_types = filters.get("types") or []
        allowed_types = {item.value for item in ProjectType}
        types = [item for item in raw_types if item in allowed_types]
        if types:
            conditions.append(Project.type.in_(types))

        exclude_owner_id = self._to_int(filters.get("exclude_owner_id"))
        if exclude_owner_id is not None:
            conditions.append(Project.owner_id != exclude_owner_id)

        subscribers_from = self._to_int(filters.get("subscribers_from"))
        subscribers_to = self._to_int(filters.get("subscribers_to"))
        if subscribers_from is not None:
            conditions.append(Project.subscribers_count >= subscribers_from)
        if subscribers_to is not None:
            conditions.append(Project.subscribers_count <= subscribers_to)

        price_from = self._to_decimal(filters.get("price_from"))
        price_to = self._to_decimal(filters.get("price_to"))
        if price_from is not None:
            conditions.append(Service.price >= price_from)
        if price_to is not None:
            conditions.append(Service.price <= price_to)

        min_rating = self._to_decimal(filters.get("min_rating"))
        if min_rating is not None:
            conditions.append(Project.avg_rating >= min_rating)

        if filters.get("only_verified"):
            conditions.append(Project.is_verified.is_(True))
        if filters.get("only_vp"):
            conditions.append(Service.vp_type.is_not(None))
        vp_type = str(filters.get("vp_type") or "").strip().lower()
        if vp_type in {item.value for item in VPType}:
            conditions.append(Service.vp_type == VPType(vp_type))

        raw_search = str(filters.get("search") or "").strip()
        if raw_search:
            search = raw_search[1:] if raw_search.startswith("@") else raw_search
            pattern = f"%{search}%"
            conditions.append(
                or_(
                    Project.username.ilike(pattern),
                    Project.title.ilike(pattern),
                    Service.title.ilike(pattern),
                )
            )

        return conditions

    @staticmethod
    def _apply_catalog_sort(query, sort: str):
        now = datetime.now(timezone.utc)

        boost_rank = case(
            (
                and_(
                    Project.is_boosted.is_(True),
                    Project.boost_until.is_not(None),
                    Project.boost_until > now,
                ),
                1,
            ),
            else_=0,
        )
        pro_rank = case(
            (
                and_(
                    User.is_pro.is_(True),
                    User.pro_until.is_not(None),
                    User.pro_until > now,
                ),
                1,
            ),
            else_=0,
        )

        if sort == "rating_desc":
            return query.order_by(
                Project.avg_rating.desc(),
                Project.total_deals.desc(),
                Service.created_at.desc(),
            )
        if sort == "price_asc":
            return query.order_by(
                Service.price.asc(),
                Project.avg_rating.desc(),
                Service.created_at.desc(),
            )
        if sort == "price_desc":
            return query.order_by(
                Service.price.desc(),
                Project.avg_rating.desc(),
                Service.created_at.desc(),
            )
        if sort == "subs_desc":
            return query.order_by(
                Project.subscribers_count.desc(),
                Project.avg_rating.desc(),
                Service.created_at.desc(),
            )

        return query.order_by(
            desc(boost_rank),
            desc(pro_rank),
            Project.avg_rating.desc(),
            Project.total_deals.desc(),
            Service.created_at.desc(),
        )

    @staticmethod
    def _to_int(value: Any) -> int | None:
        if value is None:
            return None
        try:
            parsed = int(str(value).strip())
        except (TypeError, ValueError):
            return None
        return parsed if parsed >= 0 else None

    @staticmethod
    def _to_decimal(value: Any) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, Decimal):
            return value
        try:
            parsed = Decimal(str(value).strip().replace(",", "."))
        except (InvalidOperation, ValueError):
            return None
        return parsed if parsed >= 0 else None
