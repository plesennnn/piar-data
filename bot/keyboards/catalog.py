from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def catalog_card_keyboard(service_id: int, is_favorite: bool = False) -> InlineKeyboardMarkup:
    favorite_text = "⭐ В избранном" if is_favorite else "☆ В избранное"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🛒 Откликнуться", callback_data=f"deal_create_{service_id}")],
            [InlineKeyboardButton(text=favorite_text, callback_data=f"fav_toggle_{service_id}")],
        ]
    )


def catalog_actions_keyboard(
    has_search: bool = False,
    back_callback: str = "back_menu",
) -> InlineKeyboardMarkup:
    search_button = InlineKeyboardButton(
        text="🧹 Сброс поиска" if has_search else "🔎 Поиск",
        callback_data="catalog_search_clear" if has_search else "catalog_search_open",
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⚙️ Фильтры", callback_data="catalog_filters_open"),
                InlineKeyboardButton(text="↕️ Сортировка", callback_data="catalog_sort_open"),
            ],
            [search_button],
            [InlineKeyboardButton(text="◀️ Назад", callback_data=back_callback)],
        ]
    )


def catalog_navigation_keyboard(
    service_id: int,
    page: int,
    total_pages: int,
    is_favorite: bool = False,
    has_search: bool = False,
    back_callback: str = "back_menu",
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    nav: list[InlineKeyboardButton] = []

    if page > 1:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"catalog_page_{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="noop"))
    if page < total_pages:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"catalog_page_{page + 1}"))

    if nav:
        rows.append(nav)
    rows.extend(catalog_card_keyboard(service_id, is_favorite).inline_keyboard)
    rows.extend(catalog_actions_keyboard(has_search=has_search, back_callback=back_callback).inline_keyboard)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_sort_keyboard(current_sort: str = "default") -> InlineKeyboardMarkup:
    options = [
        ("default", "🚀 Продвигаемые → PRO → рейтинг"),
        ("rating_desc", "⭐ Сначала высокий рейтинг"),
        ("price_asc", "💰 Цена по возрастанию"),
        ("price_desc", "💸 Цена по убыванию"),
        ("subs_desc", "👥 Больше подписчиков"),
    ]

    rows = []
    for key, label in options:
        mark = "✅ " if current_sort == key else ""
        rows.append(
            [InlineKeyboardButton(text=f"{mark}{label}", callback_data=f"catalog_sort_{key}")]
        )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="catalog_show")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_filters_keyboard(filters: dict | None = None) -> InlineKeyboardMarkup:
    filters = filters or {}
    selected_types = filters.get("types", [])
    subscribers_from = filters.get("subscribers_from")
    subscribers_to = filters.get("subscribers_to")
    price_from = filters.get("price_from")
    price_to = filters.get("price_to")
    min_rating = filters.get("min_rating")
    only_verified = bool(filters.get("only_verified"))
    only_vp = bool(filters.get("only_vp"))

    type_text = "Все" if not selected_types else ", ".join(selected_types)
    subs_text = f"{subscribers_from or '0'} - {subscribers_to or '∞'}"
    price_text = f"{price_from or '0'} - {price_to or '∞'}"
    rating_text = str(min_rating) if min_rating else "Любой"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Тип: {type_text}", callback_data="catfilter_type")],
            [InlineKeyboardButton(text=f"Подписчики: {subs_text}", callback_data="catfilter_subs")],
            [InlineKeyboardButton(text=f"Цена: {price_text}", callback_data="catfilter_price")],
            [InlineKeyboardButton(text=f"Мин. рейтинг: {rating_text}", callback_data="catfilter_rating")],
            [
                InlineKeyboardButton(
                    text=f"{'✅' if only_verified else '⬜'} Только вериф.",
                    callback_data="catfilter_verified_toggle",
                ),
                InlineKeyboardButton(
                    text=f"{'✅' if only_vp else '⬜'} Только ВП",
                    callback_data="catfilter_vp_toggle",
                ),
            ],
            [
                InlineKeyboardButton(text="♻️ Сбросить", callback_data="catfilter_reset"),
                InlineKeyboardButton(text="✅ Применить", callback_data="catfilter_apply"),
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="catalog_show")],
        ]
    )


def catalog_type_filter_keyboard(selected: set[str] | None = None) -> InlineKeyboardMarkup:
    selected = selected or set()
    options = [
        ("channel", "📢 Каналы"),
        ("bot", "🤖 Боты"),
        ("chat", "💬 Чаты"),
    ]

    rows = []
    for key, label in options:
        mark = "✅ " if key in selected else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark}{label}",
                    callback_data=f"catfilter_type_toggle_{key}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="✅ Готово", callback_data="catfilter_type_done"),
            InlineKeyboardButton(text="◀️ Назад", callback_data="catfilter_back"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_rating_filter_keyboard(current: float | None = None) -> InlineKeyboardMarkup:
    values = [4.0, 4.5, 5.0]
    rows = []
    for value in values:
        mark = "✅ " if current == value else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark}от {value}",
                    callback_data=f"catfilter_rating_set_{value}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="Сброс", callback_data="catfilter_rating_reset"),
            InlineKeyboardButton(text="◀️ Назад", callback_data="catfilter_back"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_empty_keyboard(has_search: bool = False) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚙️ Изменить фильтры", callback_data="catalog_filters_open")],
            [
                InlineKeyboardButton(
                    text="🧹 Сбросить фильтры и поиск",
                    callback_data="catfilter_reset",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🧹 Сбросить поиск",
                    callback_data="catalog_search_clear",
                )
            ] if has_search else [InlineKeyboardButton(text="↕️ Сортировка", callback_data="catalog_sort_open")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")],
        ]
    )
