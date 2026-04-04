import math
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.deal import PaymentMethod
from bot.db.models.service import VPType
from bot.db.repositories.deal_repo import DealRepo
from bot.db.repositories.project_repo import ProjectRepo
from bot.db.repositories.service_repo import ServiceRepo
from bot.keyboards.deal import seller_pending_keyboard
from bot.services.notifications import NotificationService
from bot.utils.constants import CATALOG_DETAIL_PAGE_SIZE
from bot.utils.formatters import fmt_coin

router = Router(name="vp")

VP_STATE_KEY = "vp_state"
SUPPORTED_PAYMENT_METHODS = {"internal", "stars", "crypto"}


class VPFSM(StatesGroup):
    choosing_source_project = State()


def _default_vp_state() -> dict[str, Any]:
    return {
        "page": 1,
        "vp_type": "all",
        "source_project_id": None,
    }


async def _get_vp_state(state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    raw = data.get(VP_STATE_KEY)
    if not isinstance(raw, dict):
        return _default_vp_state()
    result = _default_vp_state()
    result["page"] = max(1, int(raw.get("page", 1)))
    vp_type = str(raw.get("vp_type", "all"))
    result["vp_type"] = vp_type if vp_type in {"all", "mutual", "paid_vp"} else "all"
    source_id = raw.get("source_project_id")
    result["source_project_id"] = int(source_id) if isinstance(source_id, int) else None
    return result


async def _save_vp_state(state: FSMContext, vp_state: dict[str, Any]) -> None:
    await state.update_data(**{VP_STATE_KEY: vp_state})


async def _safe_edit_text(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    if not callback.message:
        return
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


def _vp_type_label(vp_type: str | None) -> str:
    if vp_type == "mutual":
        return "🤝 Взаимный ВП"
    if vp_type == "paid_vp":
        return "💸 Платный ВП"
    return "Все"


def _payments_label(methods: list[str]) -> str:
    labels = {"internal": "ADcoin", "stars": "Stars", "crypto": "Crypto"}
    return ", ".join(labels.get(item, item) for item in methods)


def _vp_offer_keyboard(
    service_id: int,
    page: int,
    total_pages: int,
    source_project_title: str | None,
    vp_type: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    nav: list[InlineKeyboardButton] = []
    if page > 1:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"vp_page_{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="noop"))
    if page < total_pages:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"vp_page_{page + 1}"))
    rows.append(nav)

    project_text = (
        f"📢 Проект: {source_project_title[:24]}"
        if source_project_title
        else "📢 Выбрать мой проект"
    )
    rows.append([InlineKeyboardButton(text=project_text, callback_data="vp_pick_project")])
    rows.append([InlineKeyboardButton(text="🤝 Отправить запрос ВП", callback_data=f"vp_request_{service_id}")])

    rows.append(
        [
            InlineKeyboardButton(
                text=f"{'✅ ' if vp_type == 'all' else ''}Все",
                callback_data="vp_type_all",
            ),
            InlineKeyboardButton(
                text=f"{'✅ ' if vp_type == 'mutual' else ''}Взаимный",
                callback_data="vp_type_mutual",
            ),
            InlineKeyboardButton(
                text=f"{'✅ ' if vp_type == 'paid_vp' else ''}Платный",
                callback_data="vp_type_paid_vp",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="📥 Входящие ВП", callback_data="vp_incoming"),
            InlineKeyboardButton(text="📤 Мои запросы", callback_data="vp_outgoing"),
        ]
    )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _vp_empty_keyboard(vp_type: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Выбрать мой проект", callback_data="vp_pick_project")],
            [
                InlineKeyboardButton(
                    text=f"{'✅ ' if vp_type == 'all' else ''}Все",
                    callback_data="vp_type_all",
                ),
                InlineKeyboardButton(
                    text=f"{'✅ ' if vp_type == 'mutual' else ''}Взаимный",
                    callback_data="vp_type_mutual",
                ),
                InlineKeyboardButton(
                    text=f"{'✅ ' if vp_type == 'paid_vp' else ''}Платный",
                    callback_data="vp_type_paid_vp",
                ),
            ],
            [
                InlineKeyboardButton(text="📥 Входящие ВП", callback_data="vp_incoming"),
                InlineKeyboardButton(text="📤 Мои запросы", callback_data="vp_outgoing"),
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")],
        ]
    )


def _choose_project_keyboard(projects) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for project in projects[:20]:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{project.title} (@{project.username})",
                    callback_data=f"vp_set_project_{project.project_id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="◀️ К ВП", callback_data="vp_show")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _vp_payment_keyboard(service_id: int, source_project_id: int, methods: list[str]) -> InlineKeyboardMarkup:
    labels = {
        "internal": "💰 ADcoin",
        "stars": "⭐ Stars",
        "crypto": "🪙 Crypto",
    }
    rows: list[list[InlineKeyboardButton]] = []
    for method in methods:
        rows.append(
            [
                InlineKeyboardButton(
                    text=labels.get(method, method),
                    callback_data=f"vp_pay_{service_id}_{source_project_id}_{method}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="◀️ К ВП", callback_data="vp_show")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _vp_deals_keyboard(deals) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"Сделка #{deal.deal_id}", callback_data=f"deal_view_{deal.deal_id}")]
        for deal in deals[:20]
    ]
    rows.append([InlineKeyboardButton(text="◀️ К ВП", callback_data="vp_show")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _build_vp_view(
    session: AsyncSession,
    vp_state: dict[str, Any],
    user_id: int,
) -> tuple[str, InlineKeyboardMarkup, dict[str, Any]]:
    page = max(1, int(vp_state["page"]))
    vp_type = vp_state["vp_type"]
    source_project_id = vp_state.get("source_project_id")

    filters: dict[str, Any] = {
        "only_vp": True,
        "exclude_owner_id": user_id,
    }
    if vp_type in {"mutual", "paid_vp"}:
        filters["vp_type"] = vp_type

    repo = ServiceRepo(session)
    total_items = await repo.count_catalog(filters)
    total_pages = max(1, math.ceil(total_items / CATALOG_DETAIL_PAGE_SIZE))
    if page > total_pages:
        page = total_pages

    source_project_title: str | None = None
    if source_project_id:
        source_project = await ProjectRepo(session).get(source_project_id)
        if source_project and source_project.is_active:
            source_project_title = source_project.title
        else:
            source_project_id = None

    normalized = {
        "page": page,
        "vp_type": vp_type,
        "source_project_id": source_project_id,
    }

    if total_items == 0:
        text = (
            "🤝 <b>Взаимный пиар</b>\n\n"
            f"Фильтр: <b>{_vp_type_label(vp_type)}</b>\n"
            "Подходящих VP-предложений пока нет."
        )
        return text, _vp_empty_keyboard(vp_type), normalized

    rows = await repo.list_catalog(
        filters=filters,
        sort="default",
        page=page,
        page_size=CATALOG_DETAIL_PAGE_SIZE,
    )
    if not rows:
        text = "🤝 <b>Взаимный пиар</b>\n\nПодходящих VP-предложений пока нет."
        return text, _vp_empty_keyboard(vp_type), normalized

    service, project, owner = rows[0]
    vp_type_text = _vp_type_label(service.vp_type.value if service.vp_type else None)
    owner_text = f"@{owner.username}" if owner.username else f"ID {owner.user_id}"
    text = (
        "🤝 <b>Взаимный пиар</b>\n\n"
        f"Тип: <b>{vp_type_text}</b>\n"
        f"Проект: <b>{project.title}</b> (@{project.username})\n"
        f"Владелец: {owner_text}\n"
        f"Услуга: <b>{service.title}</b>\n"
        f"Цена: {fmt_coin(service.price)}\n"
        f"Оплата: {_payments_label(service.payment_methods)}\n"
        f"Срок: {service.deadline_hours}ч\n"
        f"Мой проект: <b>{source_project_title or 'не выбран'}</b>"
    )
    kb = _vp_offer_keyboard(
        service_id=service.service_id,
        page=page,
        total_pages=total_pages,
        source_project_title=source_project_title,
        vp_type=vp_type,
    )
    return text, kb, normalized


async def _render_vp_message(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return
    vp_state = await _get_vp_state(state)
    text, kb, normalized = await _build_vp_view(session, vp_state, message.from_user.id)
    await _save_vp_state(state, normalized)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def _render_vp_callback(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user:
        return
    vp_state = await _get_vp_state(state)
    text, kb, normalized = await _build_vp_view(session, vp_state, callback.from_user.id)
    await _save_vp_state(state, normalized)
    await _safe_edit_text(callback, text, kb)
    await callback.answer()


def _parse_id_from_prefix(data: str, prefix: str) -> int | None:
    if not data.startswith(prefix):
        return None
    try:
        return int(data.replace(prefix, "", 1))
    except ValueError:
        return None


async def _create_vp_deal(
    callback: CallbackQuery,
    session: AsyncSession,
    source_project_id: int,
    service_id: int,
    method: str,
) -> bool:
    if not callback.from_user or not callback.message:
        return False
    if method not in SUPPORTED_PAYMENT_METHODS:
        await callback.answer("Метод оплаты не поддерживается", show_alert=True)
        return False

    project_repo = ProjectRepo(session)
    service_repo = ServiceRepo(session)
    source_project = await project_repo.get(source_project_id)
    if not source_project or not source_project.is_active:
        await callback.answer("Ваш проект не найден или неактивен", show_alert=True)
        return False
    has_access = await project_repo.is_owner_or_manager(source_project_id, callback.from_user.id)
    if not has_access:
        await callback.answer("Нет доступа к выбранному проекту", show_alert=True)
        return False

    service = await service_repo.get(service_id)
    if not service or not service.is_active or service.vp_type is None:
        await callback.answer("VP-услуга недоступна", show_alert=True)
        return False

    target_project = await project_repo.get(service.project_id)
    if not target_project or not target_project.is_active:
        await callback.answer("Проект продавца недоступен", show_alert=True)
        return False
    if target_project.owner_id == callback.from_user.id:
        await callback.answer("Нельзя отправить VP-запрос самому себе", show_alert=True)
        return False
    if source_project.project_id == target_project.project_id:
        await callback.answer("Нельзя отправить VP-запрос своему же проекту", show_alert=True)
        return False
    if method not in service.payment_methods:
        await callback.answer("Этот способ оплаты не доступен у услуги", show_alert=True)
        return False

    deal = await DealRepo(session).create(
        buyer_id=callback.from_user.id,
        seller_id=target_project.owner_id,
        service_id=service.service_id,
        amount=service.price,
        payment_method=PaymentMethod(method),
    )
    amount_text = fmt_coin(service.price)
    notifier = NotificationService(callback.bot)
    await notifier.notify_vp_request(
        owner_id=target_project.owner_id,
        deal_id=deal.deal_id,
        source_project_title=source_project.title,
        source_project_username=source_project.username,
        service_title=service.title,
        vp_type_label=_vp_type_label(service.vp_type.value if service.vp_type else None),
        amount=service.price,
        reply_markup=seller_pending_keyboard(deal.deal_id),
    )

    await _safe_edit_text(
        callback,
        "✅ <b>Запрос ВП отправлен</b>\n\n"
        f"Сделка: #{deal.deal_id}\n"
        f"Проект: <b>{source_project.title}</b>\n"
        f"Кому: <b>{target_project.title}</b>\n"
        f"Услуга: {service.title}\n"
        f"Сумма: {amount_text}",
        InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="ℹ️ Открыть сделку", callback_data=f"deal_view_{deal.deal_id}")],
                [InlineKeyboardButton(text="◀️ К ВП", callback_data="vp_show")],
            ]
        ),
    )
    await callback.answer("Запрос отправлен")
    return True


@router.message(Command("vp"))
async def cmd_vp(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _save_vp_state(state, _default_vp_state())
    await _render_vp_message(message, session, state)


@router.callback_query(F.data == "vp_open")
async def vp_open(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _save_vp_state(state, _default_vp_state())
    await _render_vp_callback(callback, session, state)


@router.callback_query(F.data == "vp_show")
async def vp_show(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await _render_vp_callback(callback, session, state)


@router.callback_query(F.data.regexp(r"^vp_page_\d+$"))
async def vp_page(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.data:
        return
    page = int(callback.data.split("_")[-1])
    vp_state = await _get_vp_state(state)
    vp_state["page"] = max(1, page)
    await _save_vp_state(state, vp_state)
    await _render_vp_callback(callback, session, state)


@router.callback_query(F.data.regexp(r"^vp_type_(all|mutual|paid_vp)$"))
async def vp_set_type(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.data:
        return
    vp_type = callback.data.replace("vp_type_", "", 1)
    vp_state = await _get_vp_state(state)
    vp_state["vp_type"] = vp_type
    vp_state["page"] = 1
    await _save_vp_state(state, vp_state)
    await _render_vp_callback(callback, session, state)


@router.callback_query(F.data == "vp_pick_project")
async def vp_pick_project(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user:
        return
    projects = await ProjectRepo(session).list_by_user(callback.from_user.id)
    projects = [item for item in projects if item.is_active]
    if not projects:
        await callback.answer("Сначала создайте проект через /addproject", show_alert=True)
        return
    await state.set_state(VPFSM.choosing_source_project)
    await _safe_edit_text(
        callback,
        "📢 <b>Выберите ваш проект для VP-запросов</b>:",
        _choose_project_keyboard(projects),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^vp_set_project_\d+$"))
async def vp_set_project(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user or not callback.data:
        return
    project_id = _parse_id_from_prefix(callback.data, "vp_set_project_")
    if project_id is None:
        await callback.answer("Некорректный ID проекта", show_alert=True)
        return
    repo = ProjectRepo(session)
    project = await repo.get(project_id)
    if not project or not project.is_active:
        await callback.answer("Проект не найден", show_alert=True)
        return
    has_access = await repo.is_owner_or_manager(project.project_id, callback.from_user.id)
    if not has_access:
        await callback.answer("Нет доступа к этому проекту", show_alert=True)
        return

    vp_state = await _get_vp_state(state)
    vp_state["source_project_id"] = project.project_id
    await _save_vp_state(state, vp_state)
    await state.set_state(None)
    await _render_vp_callback(callback, session, state)


@router.callback_query(F.data.regexp(r"^vp_request_\d+$"))
async def vp_request(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user or not callback.data or not callback.message:
        return
    service_id = _parse_id_from_prefix(callback.data, "vp_request_")
    if service_id is None:
        await callback.answer("Некорректный ID услуги", show_alert=True)
        return

    vp_state = await _get_vp_state(state)
    source_project_id = vp_state.get("source_project_id")
    if not source_project_id:
        await callback.answer("Сначала выберите ваш проект", show_alert=True)
        return

    service = await ServiceRepo(session).get(service_id)
    if not service or not service.is_active or service.vp_type is None:
        await callback.answer("VP-услуга недоступна", show_alert=True)
        return
    methods = [item for item in service.payment_methods if item in SUPPORTED_PAYMENT_METHODS]
    if not methods:
        await callback.answer("У услуги нет поддерживаемых способов оплаты", show_alert=True)
        return

    if len(methods) == 1:
        await _create_vp_deal(
            callback=callback,
            session=session,
            source_project_id=source_project_id,
            service_id=service_id,
            method=methods[0],
        )
        return

    await _safe_edit_text(
        callback,
        "💳 <b>Выберите способ оплаты для VP-запроса</b>:",
        _vp_payment_keyboard(service_id, source_project_id, methods),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^vp_pay_\d+_\d+_(internal|stars|crypto)$"))
async def vp_pay(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data:
        return
    try:
        _, payload = callback.data.split("vp_pay_", 1)
        service_id_raw, source_project_raw, method = payload.split("_", 2)
        service_id = int(service_id_raw)
        source_project_id = int(source_project_raw)
    except ValueError:
        await callback.answer("Некорректные данные оплаты", show_alert=True)
        return

    await _create_vp_deal(
        callback=callback,
        session=session,
        source_project_id=source_project_id,
        service_id=service_id,
        method=method,
    )


@router.callback_query(F.data == "vp_incoming")
async def vp_incoming(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user:
        return
    deals = await DealRepo(session).list_vp_by_user(callback.from_user.id, role="incoming", limit=20)
    if not deals:
        await _safe_edit_text(
            callback,
            "📥 <b>Входящие запросы ВП</b>\n\nПока нет входящих VP-запросов.",
            InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="◀️ К ВП", callback_data="vp_show")]]
            ),
        )
        await callback.answer()
        return

    lines = ["📥 <b>Входящие запросы ВП</b>"]
    for deal in deals:
        service_title = deal.service.title if deal.service else f"service#{deal.service_id}"
        lines.append(f"#{deal.deal_id} · {deal.status.value} · {service_title}")
    await _safe_edit_text(callback, "\n".join(lines), _vp_deals_keyboard(deals))
    await callback.answer()


@router.callback_query(F.data == "vp_outgoing")
async def vp_outgoing(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user:
        return
    deals = await DealRepo(session).list_vp_by_user(callback.from_user.id, role="outgoing", limit=20)
    if not deals:
        await _safe_edit_text(
            callback,
            "📤 <b>Мои запросы ВП</b>\n\nВы пока не отправляли VP-запросы.",
            InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="◀️ К ВП", callback_data="vp_show")]]
            ),
        )
        await callback.answer()
        return

    lines = ["📤 <b>Мои запросы ВП</b>"]
    for deal in deals:
        service_title = deal.service.title if deal.service else f"service#{deal.service_id}"
        lines.append(f"#{deal.deal_id} · {deal.status.value} · {service_title}")
    await _safe_edit_text(callback, "\n".join(lines), _vp_deals_keyboard(deals))
    await callback.answer()
