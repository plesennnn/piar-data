import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.user import User
from bot.utils.formatters import fmt_ban_info

logger = logging.getLogger(__name__)

BAN_EXEMPT_COMMANDS = {"/start", "/help", "/appeal"}


class BanCheckMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        session: AsyncSession = data["session"]
        user_id: int | None = None

        if isinstance(event, Message) and event.from_user:
            user_id = event.from_user.id
        elif isinstance(event, CallbackQuery) and event.from_user:
            user_id = event.from_user.id

        if user_id is None:
            return await handler(event, data)

        if isinstance(event, Message) and event.text:
            cmd = event.text.split()[0].split("@")[0].lower()
            if cmd in BAN_EXEMPT_COMMANDS:
                return await handler(event, data)
        if isinstance(event, CallbackQuery) and event.data:
            if event.data.startswith("appeal_"):
                return await handler(event, data)

        result = await session.execute(select(User).where(User.user_id == user_id))
        user = result.scalar_one_or_none()

        if user is None:
            return await handler(event, data)

        now = datetime.now(timezone.utc)

        if user.is_banned_permanent:
            await self._send_ban_message(event, "Ваш аккаунт заблокирован навсегда. Используйте /appeal для апелляции.")
            return

        if user.ban_until and user.ban_until > now:
            remaining = user.ban_until - now
            hours = int(remaining.total_seconds() // 3600)
            await self._send_ban_message(
                event,
                f"Ваш аккаунт временно заблокирован ещё {hours}ч. Используйте /appeal для апелляции.",
            )
            return

        # Бан истёк — снимаем
        if user.ban_until and user.ban_until <= now:
            user.ban_until = None

        data["user"] = user
        return await handler(event, data)

    @staticmethod
    async def _send_ban_message(event: TelegramObject, text: str) -> None:
        if isinstance(event, Message):
            await event.answer(text)
        elif isinstance(event, CallbackQuery):
            await event.answer(text, show_alert=True)
