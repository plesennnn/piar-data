from aiogram.types import CallbackQuery, Message

from bot.config import settings


def is_admin(user_id: int) -> bool:
    return user_id in settings.admin_id_list


async def require_admin_message(message: Message) -> bool:
    if not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Недостаточно прав.")
        return False
    return True


async def require_admin_callback(callback: CallbackQuery) -> bool:
    if not callback.from_user or not is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return False
    return True
