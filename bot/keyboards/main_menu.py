from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def main_menu_keyboard(is_admin: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="📢 Каталог", callback_data="menu_catalog"),
            InlineKeyboardButton(text="📋 Мои проекты", callback_data="menu_projects"),
        ],
        [
            InlineKeyboardButton(text="🤝 Мои сделки", callback_data="menu_deals"),
            InlineKeyboardButton(text="💰 Кошелёк", callback_data="menu_wallet"),
        ],
        [
            InlineKeyboardButton(text="🎫 Чеки", callback_data="menu_checks"),
            InlineKeyboardButton(text="⭐ Избранное", callback_data="menu_favorites"),
        ],
        [
            InlineKeyboardButton(text="👤 Профиль", callback_data="menu_profile"),
            InlineKeyboardButton(text="⚙️ Настройки", callback_data="menu_settings"),
        ],
        [
            InlineKeyboardButton(text="❓ Помощь", callback_data="menu_help"),
        ],
    ]

    if is_admin:
        rows.append([
            InlineKeyboardButton(text="🔧 Админ-панель", callback_data="menu_admin"),
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)
