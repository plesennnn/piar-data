from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.ban import Appeal, BanRecord, Report, ReportStatus


class BanRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_ban(self, ban_id: int) -> BanRecord | None:
        result = await self.session.execute(
            select(BanRecord).where(BanRecord.ban_id == ban_id)
        )
        return result.scalar_one_or_none()

    async def get_report(self, report_id: int) -> Report | None:
        result = await self.session.execute(
            select(Report).where(Report.report_id == report_id)
        )
        return result.scalar_one_or_none()

    async def list_reports(
        self,
        status: ReportStatus | None = None,
        limit: int = 50,
    ) -> list[Report]:
        query = select(Report).order_by(Report.created_at.desc()).limit(limit)
        if status is not None:
            query = query.where(Report.status == status)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def set_report_status(
        self,
        report_id: int,
        status: ReportStatus,
        admin_decision: str | None = None,
        resulted_in_ban: bool | None = None,
    ) -> None:
        values: dict = {
            "status": status,
            "resolved_at": datetime.now(timezone.utc),
        }
        if admin_decision is not None:
            values["admin_decision"] = admin_decision
        if resulted_in_ban is not None:
            values["resulted_in_ban"] = resulted_in_ban
        await self.session.execute(
            update(Report)
            .where(Report.report_id == report_id)
            .values(**values)
        )

    async def create_report(
        self,
        reporter_id: int,
        target_id: int,
        violation_type: str,
        evidence_links: list[str] | None = None,
    ) -> Report:
        report = Report(
            reporter_id=reporter_id,
            target_id=target_id,
            violation_type=violation_type,
            evidence_links=evidence_links or [],
            status=ReportStatus.PENDING,
            resulted_in_ban=False,
        )
        self.session.add(report)
        await self.session.flush()
        return report

    async def list_reports_by_reporter(
        self,
        reporter_id: int,
        limit: int = 20,
    ) -> list[Report]:
        result = await self.session.execute(
            select(Report)
            .where(Report.reporter_id == reporter_id)
            .order_by(Report.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_reports_for_target(
        self,
        target_id: int,
        limit: int = 20,
    ) -> list[Report]:
        result = await self.session.execute(
            select(Report)
            .where(Report.target_id == target_id)
            .order_by(Report.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def create_ban(
        self,
        target_type,
        target_id: int,
        violation_type,
        initiated_by,
        reason_text: str,
        admin_id: int | None = None,
        evidence_links: list[str] | None = None,
        is_permanent: bool = False,
        ban_until: datetime | None = None,
        visible_to_user: bool = True,
        appeal_allowed: bool = True,
    ) -> BanRecord:
        record = BanRecord(
            target_type=target_type,
            target_id=target_id,
            violation_type=violation_type,
            initiated_by=initiated_by,
            admin_id=admin_id,
            reason_text=reason_text,
            evidence_links=evidence_links or [],
            is_permanent=is_permanent,
            ban_until=ban_until,
            visible_to_user=visible_to_user,
            appeal_allowed=appeal_allowed,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def list_bans_for_target(
        self,
        target_id: int,
        target_type=None,
        limit: int = 20,
    ) -> list[BanRecord]:
        query = select(BanRecord).where(BanRecord.target_id == target_id)
        if target_type is not None:
            query = query.where(BanRecord.target_type == target_type)
        query = query.order_by(BanRecord.created_at.desc()).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def list_public_bans_for_target(
        self,
        target_id: int,
        target_type=None,
        limit: int = 20,
    ) -> list[BanRecord]:
        query = select(BanRecord).where(
            BanRecord.target_id == target_id,
            BanRecord.visible_to_user.is_(True),
        )
        if target_type is not None:
            query = query.where(BanRecord.target_type == target_type)
        query = query.order_by(BanRecord.created_at.desc()).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_appeal(self, appeal_id: int) -> Appeal | None:
        result = await self.session.execute(
            select(Appeal).where(Appeal.appeal_id == appeal_id)
        )
        return result.scalar_one_or_none()

    async def list_appeals(
        self,
        status: ReportStatus | None = None,
        limit: int = 50,
    ) -> list[Appeal]:
        query = select(Appeal).order_by(Appeal.created_at.desc()).limit(limit)
        if status is not None:
            query = query.where(Appeal.status == status)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def set_appeal_status(
        self,
        appeal_id: int,
        status: ReportStatus,
        admin_response: str | None = None,
    ) -> None:
        values: dict = {
            "status": status,
            "resolved_at": datetime.now(timezone.utc),
        }
        if admin_response is not None:
            values["admin_response"] = admin_response
        await self.session.execute(
            update(Appeal)
            .where(Appeal.appeal_id == appeal_id)
            .values(**values)
        )

    async def create_appeal(
        self,
        ban_id: int,
        user_id: int,
        appeal_text: str,
    ) -> Appeal:
        appeal = Appeal(
            ban_id=ban_id,
            user_id=user_id,
            appeal_text=appeal_text,
            status=ReportStatus.PENDING,
        )
        self.session.add(appeal)
        await self.session.flush()
        return appeal

    async def has_pending_appeal(self, ban_id: int, user_id: int) -> bool:
        result = await self.session.execute(
            select(Appeal.appeal_id).where(
                Appeal.ban_id == ban_id,
                Appeal.user_id == user_id,
                Appeal.status == ReportStatus.PENDING,
            )
        )
        return result.scalar_one_or_none() is not None

    async def list_user_bans(
        self,
        user_id: int,
        target_type=None,
        only_appealable: bool = False,
        only_active: bool = False,
        limit: int = 20,
    ) -> list[BanRecord]:
        query = select(BanRecord).where(BanRecord.target_id == user_id)
        if target_type is not None:
            query = query.where(BanRecord.target_type == target_type)
        if only_appealable:
            query = query.where(BanRecord.appeal_allowed.is_(True))
        if only_active:
            now = datetime.now(timezone.utc)
            query = query.where(
                (BanRecord.is_permanent.is_(True))
                | (BanRecord.ban_until.is_(None))
                | (BanRecord.ban_until > now)
            )
        query = query.order_by(BanRecord.created_at.desc()).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())
