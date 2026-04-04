import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter, TelegramForbiddenError
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import ErrorEvent
from redis.asyncio import Redis

from bot.config import settings
from bot.middlewares.db import DbSessionMiddleware
from bot.middlewares.group_filter import GroupFilterMiddleware
from bot.middlewares.ban_check import BanCheckMiddleware
from bot.middlewares.tos_check import TosCheckMiddleware

from bot.handlers import appeal, catalog, check, deal, dispute, favorites, menu, profile, project, report, review, service, start, vp, wallet
from bot.handlers import settings as settings_handler
from bot.handlers.admin import appeals as admin_appeals, disputes as admin_disputes, finance, panel, projects, reports, users
from bot.services.scheduler import build_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _register_routers(dp: Dispatcher) -> None:
    dp.include_router(panel.router)
    dp.include_router(admin_disputes.router)
    dp.include_router(reports.router)
    dp.include_router(admin_appeals.router)
    dp.include_router(users.router)
    dp.include_router(projects.router)
    dp.include_router(finance.router)
    dp.include_router(start.router)
    dp.include_router(profile.router)
    dp.include_router(settings_handler.router)
    dp.include_router(favorites.router)
    dp.include_router(menu.router)
    dp.include_router(catalog.router)
    dp.include_router(deal.router)
    dp.include_router(dispute.router)
    dp.include_router(wallet.router)
    dp.include_router(vp.router)
    dp.include_router(check.router)
    dp.include_router(report.router)
    dp.include_router(appeal.router)
    dp.include_router(review.router)
    dp.include_router(project.router)
    dp.include_router(service.router)


def _register_middlewares(dp: Dispatcher) -> None:
    dp.message.middleware(GroupFilterMiddleware())
    dp.callback_query.middleware(GroupFilterMiddleware())

    dp.message.middleware(DbSessionMiddleware())
    dp.callback_query.middleware(DbSessionMiddleware())

    dp.message.middleware(BanCheckMiddleware())
    dp.callback_query.middleware(BanCheckMiddleware())

    dp.message.middleware(TosCheckMiddleware())
    dp.callback_query.middleware(TosCheckMiddleware())


async def main() -> None:
    redis = Redis.from_url(settings.redis_url)
    storage = RedisStorage(redis=redis)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    scheduler = build_scheduler(bot=bot, redis=redis)
    dp = Dispatcher(storage=storage)

    _register_middlewares(dp)
    _register_routers(dp)

    # ── Global error handler — prevents bot from crashing on unhandled exceptions ──
    @dp.errors()
    async def _global_error_handler(event: ErrorEvent) -> bool:
        exc = event.exception

        # Telegram rate-limit — just log and retry later
        if isinstance(exc, TelegramRetryAfter):
            logger.warning("Rate-limited by Telegram, retry after %s s", exc.retry_after)
            return True

        # User blocked the bot — nothing to do
        if isinstance(exc, TelegramForbiddenError):
            logger.info("User blocked the bot: %s", exc)
            return True

        # Harmless "message is not modified" — ignore
        if isinstance(exc, TelegramBadRequest) and "message is not modified" in str(exc):
            return True

        logger.exception("Unhandled error in update %s", event.update, exc_info=exc)
        return True  # swallow so the polling loop keeps running

    logger.info("Bot starting...")
    scheduler.start()
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await redis.aclose()
        logger.info("Bot stopped.")


if __name__ == "__main__":
    asyncio.run(main())
