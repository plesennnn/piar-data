"""Middleware that restricts bot functionality in group chats.

In groups only these commands are allowed:
  /report, /appeal, /chek, /list, /help, /start
Everything else (menu, deals, wallet, etc.) is silently ignored.
"""
import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Message, TelegramObject

logger = logging.getLogger(__name__)

# Commands that work in groups
_GROUP_ALLOWED_COMMANDS = {
    "/start", "/help",
    "/report", "/appeal", "/chek", "/list",
}

# Callback prefixes that work in groups
_GROUP_ALLOWED_CB_PREFIXES = (
    "report_", "appeal_", "tos_",
)


class GroupFilterMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        chat_type: str | None = None

        if isinstance(event, Message) and event.chat:
            chat_type = event.chat.type
        elif isinstance(event, CallbackQuery) and event.message and event.message.chat:
            chat_type = event.message.chat.type

        # Private chats — no restrictions
        if chat_type is None or chat_type == ChatType.PRIVATE:
            return await handler(event, data)

        # ── Group / supergroup / channel ──

        if isinstance(event, Message):
            if event.text:
                cmd = event.text.split()[0].split("@")[0].lower()
                if cmd in _GROUP_ALLOWED_COMMANDS:
                    return await handler(event, data)
                # Also allow "чек @username" pattern
                if event.text.strip().lower().startswith("чек "):
                    return await handler(event, data)
            # FSM text in groups — allow if in report/appeal state
            fsm_ctx = data.get("state")
            if fsm_ctx:
                state = await fsm_ctx.get_state()
                if state and any(state.startswith(prefix) for prefix in ("ReportFSM:", "AppealFSM:")):
                    return await handler(event, data)
            # Silently ignore everything else
            return

        if isinstance(event, CallbackQuery):
            cb_data = event.data or ""
            if any(cb_data.startswith(prefix) for prefix in _GROUP_ALLOWED_CB_PREFIXES):
                return await handler(event, data)
            await event.answer(
                "Эта функция доступна только в личных сообщениях с ботом.",
                show_alert=True,
            )
            return

        return await handler(event, data)
