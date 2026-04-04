import logging
from datetime import datetime, timedelta, timezone

import aiohttp
from aiogram import Bot
from redis.asyncio import Redis
from sqlalchemy import select

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from bot.db.base import async_session_factory
from bot.db.models.project import Project
from bot.db.repositories.deal_repo import DealRepo
from bot.services.escrow import EscrowService
from bot.services.notifications import NotificationService
from bot.utils.constants import (
    DEAL_DEADLINE_REMINDER_HOURS,
    PHOTO_CHECK_INTERVAL_DAYS,
    STATS_HIDE_OUTDATED_DAYS,
    STATS_WARN_OUTDATED_DAYS,
)

logger = logging.getLogger(__name__)

_bot: Bot | None = None
_redis: Redis | None = None


def _coerce_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def _redis_set_once(key: str, ttl_seconds: int) -> bool:
    if _redis is None:
        return False
    result = await _redis.set(key, "1", ex=max(ttl_seconds, 1), nx=True)
    return bool(result)


async def _is_url_alive(url: str) -> bool:
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as client:
            try:
                async with client.head(url, allow_redirects=True) as resp:
                    if 200 <= resp.status < 400:
                        return True
                    if resp.status not in {403, 405}:
                        return False
            except aiohttp.ClientError:
                pass

            try:
                async with client.get(url, allow_redirects=True) as resp:
                    return 200 <= resp.status < 400
            except aiohttp.ClientError:
                return False
    except Exception:
        return False


async def process_deal_timeouts() -> None:
    async with async_session_factory() as session:
        deals = DealRepo(session)
        escrow = EscrowService(session)
        notifier = NotificationService(_bot) if _bot else None
        now = datetime.now(timezone.utc)

        try:
            soon_deadlines = await deals.list_deadline_soon(now=now, hours=DEAL_DEADLINE_REMINDER_HOURS)
            for deal in soon_deadlines:
                remind_key = f"scheduler:deal_remind:{deal.deal_id}"
                if not await _redis_set_once(remind_key, ttl_seconds=24 * 3600):
                    continue
                if notifier:
                    await notifier.notify_deadline_reminder(
                        seller_id=deal.seller_id,
                        deal_id=deal.deal_id,
                        deadline_at=deal.deadline_at,
                    )

            pending = await deals.list_pending_expired(now)
            for deal in pending:
                expired = await escrow.expire_deal(deal.deal_id, reason="Таймаут принятия (24ч)")
                if notifier:
                    await notifier.notify_deal_timeout_to_parties(
                        buyer_id=expired.buyer_id,
                        seller_id=expired.seller_id,
                        deal_id=expired.deal_id,
                        reason="Таймаут принятия (24ч)",
                    )

            overdue = await deals.list_overdue_execution(now)
            for deal in overdue:
                expired = await escrow.expire_deal(deal.deal_id, reason="Истёк дедлайн выполнения")
                if notifier:
                    await notifier.notify_deal_timeout_to_parties(
                        buyer_id=expired.buyer_id,
                        seller_id=expired.seller_id,
                        deal_id=expired.deal_id,
                        reason="Истёк дедлайн выполнения",
                    )

            delivered = await deals.list_delivered_autocomplete(now)
            for deal in delivered:
                completed = await escrow.complete_deal(
                    deal_id=deal.deal_id,
                    buyer_id=deal.buyer_id,
                    auto=True,
                )
                if notifier:
                    await notifier.notify_deal_autocomplete_to_parties(
                        buyer_id=completed.buyer_id,
                        seller_id=completed.seller_id,
                        deal_id=completed.deal_id,
                    )

            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Scheduler job process_deal_timeouts failed")


async def process_project_stats_health() -> None:
    if _bot is None:
        return
    async with async_session_factory() as session:
        notifier = NotificationService(_bot)
        now = datetime.now(timezone.utc)
        warn_threshold = now - timedelta(days=STATS_WARN_OUTDATED_DAYS)
        hide_threshold = now - timedelta(days=STATS_HIDE_OUTDATED_DAYS)

        try:
            projects = list(
                (
                    await session.execute(
                        select(Project).where(Project.is_active.is_(True))
                    )
                ).scalars().all()
            )
            for project in projects:
                ref_dt = project.stats_updated_at or project.created_at
                if ref_dt is None:
                    continue
                ref_dt = _coerce_utc(ref_dt)
                if ref_dt > warn_threshold:
                    continue

                outdated_days = max((now - ref_dt).days, STATS_WARN_OUTDATED_DAYS)
                warn_key = f"scheduler:stats_warn:{project.project_id}:{now.date().isoformat()}"
                if await _redis_set_once(warn_key, ttl_seconds=24 * 3600):
                    await notifier.notify_stats_outdated(
                        owner_id=project.owner_id,
                        project_title=project.title,
                        days=outdated_days,
                    )

                if ref_dt <= hide_threshold:
                    bucket = outdated_days // 7
                    hide_key = f"scheduler:stats_hide_notice:{project.project_id}:{bucket}"
                    if await _redis_set_once(hide_key, ttl_seconds=8 * 24 * 3600):
                        await notifier.notify_project_hidden_from_catalog(
                            owner_id=project.owner_id,
                            project_title=project.title,
                            days=outdated_days,
                        )

            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Scheduler job process_project_stats_health failed")


async def process_project_photo_health() -> None:
    if _bot is None:
        return
    async with async_session_factory() as session:
        notifier = NotificationService(_bot)

        try:
            projects = list(
                (
                    await session.execute(
                        select(Project).where(
                            Project.is_active.is_(True),
                            Project.cover_photo_url.is_not(None),
                        )
                    )
                ).scalars().all()
            )
            for project in projects:
                check_key = f"scheduler:photo_check:{project.project_id}"
                if not await _redis_set_once(
                    check_key,
                    ttl_seconds=PHOTO_CHECK_INTERVAL_DAYS * 24 * 3600,
                ):
                    continue

                url = (project.cover_photo_url or "").strip()
                if not url:
                    continue
                is_alive = await _is_url_alive(url)
                if is_alive:
                    continue

                project.cover_photo_url = None
                await notifier.notify_project_photo_unavailable(
                    owner_id=project.owner_id,
                    project_title=project.title,
                )

            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Scheduler job process_project_photo_health failed")


def build_scheduler(bot: Bot, redis: Redis) -> AsyncIOScheduler:
    global _bot, _redis
    _bot = bot
    _redis = redis

    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        process_deal_timeouts,
        trigger=IntervalTrigger(minutes=1),
        id="deal_timeouts",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        process_project_stats_health,
        trigger=IntervalTrigger(hours=6),
        id="project_stats_health",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return scheduler
