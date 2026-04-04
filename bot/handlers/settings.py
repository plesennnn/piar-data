import logging

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.repositories.user_repo import UserRepo
from bot.keyboards.inline import back_keyboard

logger = logging.getLogger(__name__)
router = Router(name="settings")

NOTIFY_FIELDS = {
    "notify_deals": "🤝 Сделки",
    "notify_checks": "🎫 Чеки",
    "notify_vp": "🔄 Взаимный пиар",
    "notify_system": "🔔 Системные",
}


def _settings_keyboard(user) -> InlineKeyboardMarkup:
    rows = []
    for field, label in NOTIFY_FIELDS.items():
        enabled = getattr(user, field, True)
        icon = "✅" if enabled else "❌"
        rows.append([
            InlineKeyboardButton(
                text=f"{icon} {label}",
                callback_data=f"toggle_{field}",
            )
        ])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_settings(message_or_callback, session: AsyncSession, user_id: int, edit: bool = False):
    repo = UserRepo(session)
    user = await repo.get(user_id)
    if not user:
        return

    text = (
        "⚙️ <b>Настройки уведомлений</b>\n\n"
        "Нажмите на категорию, чтобы включить/выключить уведомления:"
    )
    kb = _settings_keyboard(user)

    if edit and hasattr(message_or_callback, "message"):
        await message_or_callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    else:
        await message_or_callback.answer(text, parse_mode="HTML", reply_markup=kb)


@router.message(Command("settings"))
async def cmd_settings(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    await _show_settings(message, session, message.from_user.id)


@router.callback_query(F.data == "menu_settings")
async def menu_settings(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    await _show_settings(callback, session, callback.from_user.id, edit=True)
    await callback.answer()


@router.callback_query(F.data.startswith("toggle_notify_"))
async def toggle_notification(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return

    field = callback.data.replace("toggle_", "")
    if field not in NOTIFY_FIELDS:
        await callback.answer("Неизвестная настройка", show_alert=True)
        return

    repo = UserRepo(session)
    user = await repo.get(callback.from_user.id)
    if not user:
        await callback.answer("Ошибка", show_alert=True)
        return

    current_value = getattr(user, field, True)
    new_value = not current_value
    setattr(user, field, new_value)
    await session.flush()

    status = "включены" if new_value else "выключены"
    label = NOTIFY_FIELDS[field]
    await callback.answer(f"{label} — {status}")

    text = (
        "⚙️ <b>Настройки уведомлений</b>\n\n"
        "Нажмите на категорию, чтобы включить/выключить уведомления:"
    )
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=_settings_keyboard(user),
    )
