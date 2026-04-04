import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject

from bot.db.models.user import User

logger = logging.getLogger(__name__)

EXEMPT_COMMANDS = {"/start", "/help"}


class TosCheckMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        # Пропускаем если это /start или /help
        if isinstance(event, Message) and event.text:
            cmd = event.text.split()[0].split("@")[0]
            if cmd in EXEMPT_COMMANDS:
                return await handler(event, data)

        # Пропускаем callback с принятием правил
        if isinstance(event, CallbackQuery) and event.data:
            if event.data.startswith("tos_"):
                return await handler(event, data)

        user: User | None = data.get("user")
        if user is None:
            return await handler(event, data)

        if user.tos_accepted_at is None:
            text = (
                "⚠️ Для использования бота необходимо принять правила.\n"
                "Отправьте /start чтобы начать."
            )
            if isinstance(event, Message):
                await event.answer(text)
            elif isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            return

        return await handler(event, data)
