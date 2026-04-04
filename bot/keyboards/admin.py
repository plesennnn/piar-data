from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def admin_panel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⚖️ Споры", callback_data="admin_panel_disputes"),
                InlineKeyboardButton(text="🚨 Репорты", callback_data="admin_panel_reports"),
            ],
            [
                InlineKeyboardButton(text="📨 Апелляции", callback_data="admin_panel_appeals"),
                InlineKeyboardButton(text="👤 Пользователи", callback_data="admin_panel_users"),
            ],
            [
                InlineKeyboardButton(text="📢 Проекты", callback_data="admin_panel_projects"),
                InlineKeyboardButton(text="💰 Финансы", callback_data="admin_panel_finance"),
            ],
            [
                InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_panel_refresh"),
            ],
            [InlineKeyboardButton(text="◀️ В меню", callback_data="back_menu")],
        ]
    )


def admin_section_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_refresh")],
        ]
    )


def admin_user_actions_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⚠️ Предупредить", callback_data=f"admin_warn_help_{user_id}"),
                InlineKeyboardButton(text="⛔ Забанить", callback_data=f"admin_ban_help_{user_id}"),
            ],
            [
                InlineKeyboardButton(text="✅ Разбанить", callback_data=f"admin_unban_{user_id}"),
            ],
            [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_refresh")],
        ]
    )


def admin_project_actions_keyboard(project_id: int, is_verified: bool) -> InlineKeyboardMarkup:
    action_label = "❌ Снять верификацию" if is_verified else "✅ Верифицировать"
    action_value = "off" if is_verified else "on"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=action_label, callback_data=f"admin_verify_{project_id}_{action_value}")],
            [InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_refresh")],
        ]
    )
