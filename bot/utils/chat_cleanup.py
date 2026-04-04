"""Helpers to keep chat clean during FSM flows."""
import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

logger = logging.getLogger(__name__)

_LAST_BOT_MSG_KEY = "_last_bot_msg_id"


async def safe_delete(message: Message) -> None:
    """Silently try to delete a message (ignores errors)."""
    try:
        await message.delete()
    except Exception:
        pass


async def fsm_reply(
    user_message: Message,
    state: FSMContext,
    text: str,
    *,
    delete_user_msg: bool = True,
    **kwargs,
) -> Message:
    """Send reply, delete user's message and the previous bot prompt.

    Stores new bot message id in FSM state so next call can delete it.
    """
    # 1. Delete user's input message
    if delete_user_msg:
        await safe_delete(user_message)

    # 2. Delete previous bot prompt (stored in state)
    data = await state.get_data()
    prev_id = data.get(_LAST_BOT_MSG_KEY)
    if prev_id and user_message.chat:
        try:
            await user_message.chat.delete_message(prev_id)
        except Exception:
            pass

    # 3. Send new message and track it
    sent = await user_message.answer(text, **kwargs)
    await state.update_data({_LAST_BOT_MSG_KEY: sent.message_id})
    return sent
