from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def payment_methods_keyboard(service_id: int, methods: list[str]) -> InlineKeyboardMarkup:
    labels = {
        "internal": "💰 ADcoin",
        "stars": "⭐ Stars",
        "crypto": "🪙 Crypto",
    }
    rows = []
    for method in methods:
        rows.append(
            [
                InlineKeyboardButton(
                    text=labels.get(method, method),
                    callback_data=f"dealpay_{service_id}_{method}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="catalog_show")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def seller_pending_keyboard(deal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Принять", callback_data=f"deal_accept_{deal_id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"deal_reject_{deal_id}"),
            ],
            [InlineKeyboardButton(text="ℹ️ Открыть сделку", callback_data=f"deal_view_{deal_id}")],
        ]
    )


def seller_work_keyboard(deal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🚀 Начать", callback_data=f"deal_start_{deal_id}"),
                InlineKeyboardButton(text="📦 Отправить результат", callback_data=f"deal_deliver_{deal_id}"),
            ],
            [InlineKeyboardButton(text="ℹ️ Открыть сделку", callback_data=f"deal_view_{deal_id}")],
        ]
    )


def buyer_pending_keyboard(deal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отменить заявку", callback_data=f"deal_cancel_{deal_id}")],
            [InlineKeyboardButton(text="ℹ️ Открыть сделку", callback_data=f"deal_view_{deal_id}")],
        ]
    )


def buyer_delivered_keyboard(deal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"deal_confirm_{deal_id}"),
                InlineKeyboardButton(text="⚠️ Открыть спор", callback_data=f"deal_dispute_{deal_id}"),
            ],
            [InlineKeyboardButton(text="ℹ️ Открыть сделку", callback_data=f"deal_view_{deal_id}")],
        ]
    )


def deal_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="◀️ К сделкам", callback_data="menu_deals")]]
    )


def deal_completed_keyboard(deal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⭐ Оставить отзыв", callback_data=f"review_start_{deal_id}")],
            [InlineKeyboardButton(text="◀️ К сделкам", callback_data="menu_deals")],
        ]
    )
