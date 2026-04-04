import logging
import math
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.repositories.service_repo import ServiceRepo
from bot.keyboards.catalog import (
    catalog_empty_keyboard,
    catalog_filters_keyboard,
    catalog_navigation_keyboard,
    catalog_rating_filter_keyboard,
    catalog_sort_keyboard,
    catalog_type_filter_keyboard,
)
from bot.keyboards.inline import back_keyboard
from bot.utils.constants import CATALOG_DETAIL_PAGE_SIZE
from bot.utils.formatters import fmt_catalog_card

logger = logging.getLogger(__name__)
router = Router(name="catalog")

ALLOWED_SORTS = {"default", "rating_desc", "price_asc", "price_desc", "subs_desc"}
ALLOWED_TYPES = {"channel", "bot", "chat"}
ALLOWED_RATINGS = {"4.0", "4.5", "5.0"}


class CatalogInputFSM(StatesGroup):
    waiting_subscribers_range = State()
    waiting_price_range = State()
    waiting_search_query = State()


def _default_catalog_state() -> dict[str, Any]:
    return {
        "sort": "default",
        "page": 1,
        "filters": {
            "types": [],
            "subscribers_from": None,
            "subscribers_to": None,
            "price_from": None,
            "price_to": None,
            "min_rating": None,
            "only_verified": False,
            "only_vp": False,
            "search": None,
        },
    }


def _normalize_catalog_state(raw: dict[str, Any] | None) -> dict[str, Any]:
    state = _default_catalog_state()
    if not raw:
        return state

    sort = raw.get("sort")
    if sort in ALLOWED_SORTS:
        state["sort"] = sort

    page = raw.get("page")
    if isinstance(page, int) and page > 0:
        state["page"] = page

    raw_filters = raw.get("filters") or {}
    if isinstance(raw_filters, dict):
        types = raw_filters.get("types") or []
        state["filters"]["types"] = [item for item in types if item in ALLOWED_TYPES]

        for key in ("subscribers_from", "subscribers_to"):
            value = raw_filters.get(key)
            if isinstance(value, int) and value >= 0:
                state["filters"][key] = value

        for key in ("price_from", "price_to"):
            value = raw_filters.get(key)
            if value is not None:
                state["filters"][key] = str(value)

        rating = raw_filters.get("min_rating")
        if rating is not None and str(rating) in ALLOWED_RATINGS:
            state["filters"]["min_rating"] = str(rating)

        state["filters"]["only_verified"] = bool(raw_filters.get("only_verified"))
        state["filters"]["only_vp"] = bool(raw_filters.get("only_vp"))

        search = raw_filters.get("search")
        if search:
            state["filters"]["search"] = str(search).strip()[:80]

    return state


async def _get_catalog_state(state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    return _normalize_catalog_state(data.get("catalog_state"))


async def _save_catalog_state(state: FSMContext, catalog_state: dict[str, Any]) -> None:
    await state.update_data(catalog_state=_normalize_catalog_state(catalog_state))


async def _reset_catalog_state(state: FSMContext) -> dict[str, Any]:
    await state.clear()
    catalog_state = _default_catalog_state()
    await _save_catalog_state(state, catalog_state)
    return catalog_state


def _to_decimal_string(value: Decimal) -> str:
    normalized = value.normalize()
    return format(normalized, "f")


def _parse_non_negative_decimal(raw: str) -> Decimal | None:
    try:
        value = Decimal(raw.strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    if value < 0:
        return None
    return value


def _parse_int_range(raw: str) -> tuple[int | None, int | None] | None:
    text = raw.strip()
    if "-" not in text:
        return None
    left, right = [part.strip() for part in text.split("-", 1)]
    if not left and not right:
        return None

    min_value = None if not left else int(left) if left.isdigit() else None
    max_value = None if not right else int(right) if right.isdigit() else None

    if left and min_value is None:
        return None
    if right and max_value is None:
        return None
    if min_value is not None and max_value is not None and min_value > max_value:
        return None
    return min_value, max_value


def _parse_decimal_range(raw: str) -> tuple[str | None, str | None] | None:
    text = raw.strip()
    if "-" not in text:
        return None
    left, right = [part.strip() for part in text.split("-", 1)]
    if not left and not right:
        return None

    min_value = _parse_non_negative_decimal(left) if left else None
    max_value = _parse_non_negative_decimal(right) if right else None
    if left and min_value is None:
        return None
    if right and max_value is None:
        return None
    if min_value is not None and max_value is not None and min_value > max_value:
        return None

    return (
        _to_decimal_string(min_value) if min_value is not None else None,
        _to_decimal_string(max_value) if max_value is not None else None,
    )


def _stats_outdated_days(stats_updated_at) -> int:
    if not stats_updated_at:
        return 0
    now = datetime.now(timezone.utc)
    return max(0, (now - stats_updated_at).days)


def _is_boost_active(project) -> bool:
    now = datetime.now(timezone.utc)
    return bool(project.is_boosted and project.boost_until and project.boost_until > now)


def _is_pro_active(owner) -> bool:
    now = datetime.now(timezone.utc)
    return bool(owner.is_pro and owner.pro_until and owner.pro_until > now)


async def _safe_edit_text(callback: CallbackQuery, text: str, reply_markup) -> None:
    if not callback.message:
        return
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


async def _render_catalog_message(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    catalog_state = await _get_catalog_state(state)
    text, kb, normalized = await _build_catalog_view(session, catalog_state)
    await _save_catalog_state(state, normalized)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def _render_catalog_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    await state.set_state(None)
    catalog_state = await _get_catalog_state(state)
    text, kb, normalized = await _build_catalog_view(session, catalog_state)
    await _save_catalog_state(state, normalized)
    await _safe_edit_text(callback, text, kb)
    await callback.answer()


async def _build_catalog_view(
    session: AsyncSession,
    catalog_state: dict[str, Any],
):
    repo = ServiceRepo(session)
    filters = catalog_state["filters"]
    page = max(1, int(catalog_state["page"]))
    sort = catalog_state["sort"] if catalog_state["sort"] in ALLOWED_SORTS else "default"

    total_items = await repo.count_catalog(filters)
    total_pages = max(1, math.ceil(total_items / CATALOG_DETAIL_PAGE_SIZE))
    if page > total_pages:
        page = total_pages

    has_search = bool(filters.get("search"))
    normalized_state = {
        "sort": sort,
        "page": page,
        "filters": filters,
    }

    if total_items == 0:
        text = "🔎 <b>Каталог</b>\n\nНичего не найдено по текущим фильтрам."
        return text, catalog_empty_keyboard(has_search=has_search), normalized_state

    rows = await repo.list_catalog(
        filters=filters,
        sort=sort,
        page=page,
        page_size=CATALOG_DETAIL_PAGE_SIZE,
    )
    if not rows:
        text = "🔎 <b>Каталог</b>\n\nНичего не найдено по текущим фильтрам."
        return text, catalog_empty_keyboard(has_search=has_search), normalized_state

    service, project, owner = rows[0]
    text = fmt_catalog_card(
        project_title=project.title,
        project_username=project.username,
        project_type=project.type.value,
        subscribers=project.subscribers_count,
        avg_rating=project.avg_rating,
        total_deals=project.total_deals,
        is_verified=project.is_verified,
        is_boosted=_is_boost_active(project),
        is_pro=_is_pro_active(owner),
        service_title=service.title,
        service_price=service.price,
        payment_methods=service.payment_methods,
        deadline_hours=service.deadline_hours,
        vp_type=service.vp_type.value if service.vp_type else None,
        service_description=service.description,
        stats_outdated_days=_stats_outdated_days(project.stats_updated_at),
    )
    kb = catalog_navigation_keyboard(
        service_id=service.service_id,
        page=page,
        total_pages=total_pages,
        has_search=has_search,
    )
    return text, kb, normalized_state


async def _show_filters(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(None)
    filters = (await _get_catalog_state(state))["filters"]
    text = (
        "⚙️ <b>Фильтры каталога</b>\n\n"
        "Выберите параметры. Для диапазонов подписчиков и цены будет запрошен ввод."
    )
    await _safe_edit_text(callback, text, catalog_filters_keyboard(filters))
    await callback.answer()


@router.message(Command("catalog"))
async def cmd_catalog(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await _reset_catalog_state(state)
    await _render_catalog_message(message, session, state)


@router.callback_query(F.data == "menu_catalog")
async def menu_catalog(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await _reset_catalog_state(state)
    await _render_catalog_callback(callback, session, state)


@router.callback_query(F.data == "catalog_show")
async def catalog_show(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await _render_catalog_callback(callback, session, state)


@router.callback_query(F.data.regexp(r"^catalog_page_\d+$"))
async def catalog_page(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.data:
        return
    page = int(callback.data.split("_")[-1])
    catalog_state = await _get_catalog_state(state)
    catalog_state["page"] = max(1, page)
    await _save_catalog_state(state, catalog_state)
    await _render_catalog_callback(callback, session, state)


@router.callback_query(F.data == "catalog_sort_open")
async def catalog_sort_open(callback: CallbackQuery, state: FSMContext) -> None:
    catalog_state = await _get_catalog_state(state)
    await _safe_edit_text(
        callback,
        "↕️ <b>Сортировка каталога</b>\n\nВыберите порядок показа карточек:",
        catalog_sort_keyboard(catalog_state["sort"]),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^catalog_sort_(default|rating_desc|price_asc|price_desc|subs_desc)$"))
async def catalog_sort_select(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.data:
        return
    sort = callback.data.replace("catalog_sort_", "")
    catalog_state = await _get_catalog_state(state)
    catalog_state["sort"] = sort
    catalog_state["page"] = 1
    await _save_catalog_state(state, catalog_state)
    await _render_catalog_callback(callback, session, state)


@router.callback_query(F.data == "catalog_filters_open")
async def catalog_filters_open(callback: CallbackQuery, state: FSMContext) -> None:
    await _show_filters(callback, state)


@router.callback_query(F.data == "catfilter_back")
async def catfilter_back(callback: CallbackQuery, state: FSMContext) -> None:
    await _show_filters(callback, state)


@router.callback_query(F.data == "catfilter_apply")
async def catfilter_apply(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    catalog_state = await _get_catalog_state(state)
    catalog_state["page"] = 1
    await _save_catalog_state(state, catalog_state)
    await _render_catalog_callback(callback, session, state)


@router.callback_query(F.data == "catfilter_reset")
async def catfilter_reset(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    catalog_state = await _get_catalog_state(state)
    catalog_state["filters"] = _default_catalog_state()["filters"]
    catalog_state["page"] = 1
    await _save_catalog_state(state, catalog_state)
    await _render_catalog_callback(callback, session, state)


@router.callback_query(F.data == "catfilter_verified_toggle")
async def catfilter_verified_toggle(callback: CallbackQuery, state: FSMContext) -> None:
    catalog_state = await _get_catalog_state(state)
    filters = catalog_state["filters"]
    filters["only_verified"] = not bool(filters.get("only_verified"))
    await _save_catalog_state(state, catalog_state)
    await _show_filters(callback, state)


@router.callback_query(F.data == "catfilter_vp_toggle")
async def catfilter_vp_toggle(callback: CallbackQuery, state: FSMContext) -> None:
    catalog_state = await _get_catalog_state(state)
    filters = catalog_state["filters"]
    filters["only_vp"] = not bool(filters.get("only_vp"))
    await _save_catalog_state(state, catalog_state)
    await _show_filters(callback, state)


@router.callback_query(F.data == "catfilter_type")
async def catfilter_type(callback: CallbackQuery, state: FSMContext) -> None:
    catalog_state = await _get_catalog_state(state)
    selected = set(catalog_state["filters"].get("types", []))
    await _safe_edit_text(
        callback,
        "Выберите типы проектов (мультивыбор):",
        catalog_type_filter_keyboard(selected),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^catfilter_type_toggle_(channel|bot|chat)$"))
async def catfilter_type_toggle(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data:
        return
    type_value = callback.data.split("_")[-1]
    catalog_state = await _get_catalog_state(state)
    selected = set(catalog_state["filters"].get("types", []))
    if type_value in selected:
        selected.remove(type_value)
    else:
        selected.add(type_value)
    catalog_state["filters"]["types"] = sorted(selected)
    await _save_catalog_state(state, catalog_state)
    await _safe_edit_text(
        callback,
        "Выберите типы проектов (мультивыбор):",
        catalog_type_filter_keyboard(set(catalog_state["filters"]["types"])),
    )
    await callback.answer()


@router.callback_query(F.data == "catfilter_type_done")
async def catfilter_type_done(callback: CallbackQuery, state: FSMContext) -> None:
    await _show_filters(callback, state)


@router.callback_query(F.data == "catfilter_rating")
async def catfilter_rating(callback: CallbackQuery, state: FSMContext) -> None:
    catalog_state = await _get_catalog_state(state)
    current = catalog_state["filters"].get("min_rating")
    current_rating = float(current) if current else None
    await _safe_edit_text(
        callback,
        "Выберите минимальный рейтинг:",
        catalog_rating_filter_keyboard(current=current_rating),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^catfilter_rating_set_(4\.0|4\.5|5\.0)$"))
async def catfilter_rating_set(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data:
        return
    rating = callback.data.split("_")[-1]
    catalog_state = await _get_catalog_state(state)
    catalog_state["filters"]["min_rating"] = rating
    await _save_catalog_state(state, catalog_state)
    await _show_filters(callback, state)


@router.callback_query(F.data == "catfilter_rating_reset")
async def catfilter_rating_reset(callback: CallbackQuery, state: FSMContext) -> None:
    catalog_state = await _get_catalog_state(state)
    catalog_state["filters"]["min_rating"] = None
    await _save_catalog_state(state, catalog_state)
    await _show_filters(callback, state)


@router.callback_query(F.data == "catfilter_subs")
async def catfilter_subs(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CatalogInputFSM.waiting_subscribers_range)
    await _safe_edit_text(
        callback,
        "Введите диапазон подписчиков:\n"
        "Примеры: <code>1000-5000</code>, <code>1000-</code>, <code>-5000</code>\n"
        "Для очистки напишите <code>clear</code>.",
        back_keyboard("catalog_filters_open"),
    )
    await callback.answer()


@router.callback_query(F.data == "catfilter_price")
async def catfilter_price(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CatalogInputFSM.waiting_price_range)
    await _safe_edit_text(
        callback,
        "Введите диапазон цены:\n"
        "Примеры: <code>10-50</code>, <code>10-</code>, <code>-100</code>\n"
        "Для очистки напишите <code>clear</code>.",
        back_keyboard("catalog_filters_open"),
    )
    await callback.answer()


@router.message(CatalogInputFSM.waiting_subscribers_range)
async def on_subscribers_range_input(message: Message, state: FSMContext) -> None:
    if not message.text:
        return

    catalog_state = await _get_catalog_state(state)
    raw = message.text.strip().lower()
    if raw == "clear":
        catalog_state["filters"]["subscribers_from"] = None
        catalog_state["filters"]["subscribers_to"] = None
    else:
        parsed = _parse_int_range(raw)
        if parsed is None:
            await message.answer(
                "Некорректный диапазон. Используйте форматы: 1000-5000, 1000-, -5000 или clear."
            )
            return
        min_value, max_value = parsed
        catalog_state["filters"]["subscribers_from"] = min_value
        catalog_state["filters"]["subscribers_to"] = max_value

    await _save_catalog_state(state, catalog_state)
    await state.set_state(None)
    await message.answer(
        "✅ Фильтр по подписчикам обновлён.",
        reply_markup=catalog_filters_keyboard(catalog_state["filters"]),
    )


@router.message(CatalogInputFSM.waiting_price_range)
async def on_price_range_input(message: Message, state: FSMContext) -> None:
    if not message.text:
        return

    catalog_state = await _get_catalog_state(state)
    raw = message.text.strip().lower()
    if raw == "clear":
        catalog_state["filters"]["price_from"] = None
        catalog_state["filters"]["price_to"] = None
    else:
        parsed = _parse_decimal_range(raw)
        if parsed is None:
            await message.answer(
                "Некорректный диапазон. Используйте форматы: 10-50, 10-, -50 или clear."
            )
            return
        min_value, max_value = parsed
        catalog_state["filters"]["price_from"] = min_value
        catalog_state["filters"]["price_to"] = max_value

    await _save_catalog_state(state, catalog_state)
    await state.set_state(None)
    await message.answer(
        "✅ Фильтр по цене обновлён.",
        reply_markup=catalog_filters_keyboard(catalog_state["filters"]),
    )


@router.callback_query(F.data == "catalog_search_open")
async def catalog_search_open(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CatalogInputFSM.waiting_search_query)
    await _safe_edit_text(
        callback,
        "Введите строку поиска по каталогу\n"
        "(по @username проекта, названию проекта или названию услуги).\n"
        "Для очистки напишите <code>clear</code>.",
        back_keyboard("catalog_show"),
    )
    await callback.answer()


@router.message(CatalogInputFSM.waiting_search_query)
async def on_search_query_input(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not message.text:
        return

    catalog_state = await _get_catalog_state(state)
    raw = message.text.strip()
    if raw.lower() == "clear":
        catalog_state["filters"]["search"] = None
    else:
        catalog_state["filters"]["search"] = raw[:80]
    catalog_state["page"] = 1

    await _save_catalog_state(state, catalog_state)
    await state.set_state(None)
    await _render_catalog_message(message, session, state)


@router.callback_query(F.data == "catalog_search_clear")
async def catalog_search_clear(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    catalog_state = await _get_catalog_state(state)
    catalog_state["filters"]["search"] = None
    catalog_state["page"] = 1
    await _save_catalog_state(state, catalog_state)
    await _render_catalog_callback(callback, session, state)


@router.callback_query(F.data.regexp(r"^fav_toggle_\d+$"))
async def favorite_toggle_stub(callback: CallbackQuery) -> None:
    await callback.answer("Избранное будет добавлено на следующем шаге.", show_alert=True)
