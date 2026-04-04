from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.config import settings


def tos_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="📜 Читать правила",
                url=settings.rules_url,
            )
        ],
        [
            InlineKeyboardButton(
                text="✅ Принимаю правила",
                callback_data="tos_accept",
            )
        ],
    ])


def confirm_cancel_keyboard(prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"{prefix}_confirm"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"{prefix}_cancel"),
        ]
    ])


def back_keyboard(callback_data: str = "back_menu") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ Назад", callback_data=callback_data)]
    ])


def pagination_keyboard(
    prefix: str,
    current_page: int,
    total_pages: int,
) -> list[InlineKeyboardButton]:
    buttons = []
    if current_page > 1:
        buttons.append(
            InlineKeyboardButton(text="◀️", callback_data=f"{prefix}_page_{current_page - 1}")
        )
    buttons.append(
        InlineKeyboardButton(text=f"{current_page}/{total_pages}", callback_data="noop")
    )
    if current_page < total_pages:
        buttons.append(
            InlineKeyboardButton(text="▶️", callback_data=f"{prefix}_page_{current_page + 1}")
        )
    return buttons
