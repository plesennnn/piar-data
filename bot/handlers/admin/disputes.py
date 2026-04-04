from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from .common import require_admin_callback

router = Router(name="admin_disputes_panel")


@router.callback_query(F.data == "admin_panel_disputes")
async def admin_panel_disputes(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    await callback.message.edit_text(
        "⚖️ <b>Споры</b>\n\n"
        "Откройте список активных споров.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Открыть споры", callback_data="admin_disputes_refresh")],
                [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_refresh")],
            ]
        ),
    )
    await callback.answer()
