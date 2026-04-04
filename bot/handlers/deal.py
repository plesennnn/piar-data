import re

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.deal import Deal, DealStatus, PaymentMethod
from bot.db.repositories.deal_repo import DealRepo
from bot.db.repositories.project_repo import ProjectRepo
from bot.db.repositories.service_repo import ServiceRepo
from bot.db.repositories.user_repo import UserRepo
from bot.fsm.deal import DealFSM
from bot.keyboards.deal import (
    buyer_delivered_keyboard,
    buyer_pending_keyboard,
    deal_completed_keyboard,
    deal_back_keyboard,
    payment_methods_keyboard,
    seller_pending_keyboard,
    seller_work_keyboard,
)
from bot.services.antifrod import AntifrodService
from bot.services.escrow import EscrowService
from bot.services.notifications import NotificationService
from bot.utils.formatters import fmt_deal_card
from bot.utils.chat_cleanup import fsm_reply, safe_delete
from bot.utils.validators import validate_tg_link
from bot.config import settings

router = Router(name="deal")

SUPPORTED_PAYMENT_METHODS = {"internal", "stars", "crypto"}


def _parse_id_from_callback(data: str, prefix: str) -> int | None:
    if not data.startswith(prefix):
        return None
    try:
        return int(data.replace(prefix, "", 1))
    except ValueError:
        return None


def _deal_actions_keyboard(deal: Deal, viewer_id: int) -> InlineKeyboardMarkup:
    if deal.status == DealStatus.PENDING:
        if viewer_id == deal.seller_id:
            return seller_pending_keyboard(deal.deal_id)
        if viewer_id == deal.buyer_id:
            return buyer_pending_keyboard(deal.deal_id)

    if deal.status in {DealStatus.ACCEPTED, DealStatus.IN_PROGRESS} and viewer_id == deal.seller_id:
        return seller_work_keyboard(deal.deal_id)

    if deal.status == DealStatus.DELIVERED and viewer_id == deal.buyer_id:
        return buyer_delivered_keyboard(deal.deal_id)

    return deal_back_keyboard()


def _extract_links(raw: str) -> list[str]:
    if raw.strip().lower() in {"skip", "пропустить", "-"}:
        return []
    parts = re.split(r"[,\s]+", raw.strip())
    links = [item for item in parts if item]
    return links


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


async def _format_deal_text(session: AsyncSession, deal: Deal) -> str:
    users = UserRepo(session)
    buyer = await users.get(deal.buyer_id)
    seller = await users.get(deal.seller_id)
    service_title = deal.service.title if deal.service else f"service#{deal.service_id}"
    text = fmt_deal_card(
        deal_id=deal.deal_id,
        status=deal.status.value,
        amount=deal.amount,
        commission=deal.commission,
        service_title=service_title,
        buyer_username=buyer.username if buyer else None,
        seller_username=seller.username if seller else None,
        created_at=deal.created_at,
        deadline_at=deal.deadline_at,
    )
    if deal.evidence_links:
        text += "\n\n📎 Доказательства:\n" + "\n".join(f"• {link}" for link in deal.evidence_links)
    return text


async def _render_deals_menu_callback(
    callback: CallbackQuery,
    session: AsyncSession,
) -> None:
    if not callback.from_user or not callback.message:
        return

    deals = await DealRepo(session).list_by_user(callback.from_user.id, limit=20)
    if not deals:
        await _safe_edit_text(
            callback,
            "🤝 <b>Мои сделки</b>\n\nСделок пока нет.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")]]
            ),
        )
        await callback.answer()
        return

    lines = []
    buttons: list[list[InlineKeyboardButton]] = []
    for deal in deals:
        role = "Покупка" if deal.buyer_id == callback.from_user.id else "Продажа"
        service_title = deal.service.title if deal.service else f"service#{deal.service_id}"
        lines.append(f"#{deal.deal_id} · {role} · {deal.status.value} · {service_title}")
        buttons.append(
            [InlineKeyboardButton(text=f"Сделка #{deal.deal_id}", callback_data=f"deal_view_{deal.deal_id}")]
        )
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])
    await _safe_edit_text(
        callback,
        "🤝 <b>Мои сделки</b>\n\n" + "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.message(Command("mydeals"))
async def cmd_my_deals(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return

    deals = await DealRepo(session).list_by_user(message.from_user.id, limit=20)
    if not deals:
        await message.answer("🤝 У вас пока нет сделок.")
        return

    await message.answer("🤝 <b>Мои сделки</b>", parse_mode="HTML")
    for deal in deals[:10]:
        text = await _format_deal_text(session, deal)
        kb = _deal_actions_keyboard(deal, message.from_user.id)
        await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "menu_deals")
async def menu_deals(callback: CallbackQuery, session: AsyncSession) -> None:
    await _render_deals_menu_callback(callback, session)


@router.callback_query(F.data.regexp(r"^deal_create_\d+$"))
async def deal_create_start(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    service_id = _parse_id_from_callback(callback.data, "deal_create_")
    if service_id is None:
        await callback.answer("Некорректный ID услуги", show_alert=True)
        return

    service = await ServiceRepo(session).get(service_id)
    if not service or not service.is_active:
        await callback.answer("Услуга недоступна", show_alert=True)
        return

    project = await ProjectRepo(session).get(service.project_id)
    if not project or not project.is_active:
        await callback.answer("Проект недоступен", show_alert=True)
        return

    if project.owner_id == callback.from_user.id:
        await callback.answer("Нельзя открыть сделку с самим собой", show_alert=True)
        return

    methods = [m for m in service.payment_methods if m in SUPPORTED_PAYMENT_METHODS]
    if not methods:
        await callback.answer("Для услуги не настроены способы оплаты", show_alert=True)
        return

    await _safe_edit_text(
        callback,
        f"Выберите способ оплаты для сделки по услуге:\n<b>{service.title}</b>",
        reply_markup=payment_methods_keyboard(service_id=service_id, methods=methods),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^dealpay_\d+_(internal|stars|crypto)$"))
async def deal_create_confirm(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    try:
        _, payload = callback.data.split("dealpay_", 1)
        service_id_raw, method_raw = payload.rsplit("_", 1)
        service_id = int(service_id_raw)
    except ValueError:
        await callback.answer("Некорректные данные оплаты", show_alert=True)
        return

    payment_method = method_raw.strip().lower()
    if payment_method not in SUPPORTED_PAYMENT_METHODS:
        await callback.answer("Метод оплаты не поддерживается", show_alert=True)
        return

    service = await ServiceRepo(session).get(service_id)
    if not service or not service.is_active:
        await callback.answer("Услуга недоступна", show_alert=True)
        return
    if payment_method not in service.payment_methods:
        await callback.answer("Этот метод не доступен для услуги", show_alert=True)
        return

    project = await ProjectRepo(session).get(service.project_id)
    if not project or not project.is_active:
        await callback.answer("Проект недоступен", show_alert=True)
        return

    seller_id = project.owner_id
    if seller_id == callback.from_user.id:
        await callback.answer("Нельзя открыть сделку с самим собой", show_alert=True)
        return

    antifrod = AntifrodService(session)
    buyer_decision = await antifrod.check_deal_creation(
        buyer_id=callback.from_user.id,
        amount=service.price,
    )
    if not buyer_decision.allowed:
        await callback.answer(buyer_decision.message, show_alert=True)
        return

    seller_decision = await antifrod.check_seller_intake(seller_id=seller_id)
    if not seller_decision.allowed:
        await callback.answer(seller_decision.message, show_alert=True)
        return

    deal = await DealRepo(session).create(
        buyer_id=callback.from_user.id,
        seller_id=seller_id,
        service_id=service_id,
        amount=service.price,
        payment_method=PaymentMethod(payment_method),
    )

    await _safe_edit_text(
        callback,
        f"✅ Заявка на сделку создана: <b>#{deal.deal_id}</b>\n"
        f"Услуга: {service.title}\n"
        f"Сумма: {service.price}\n"
        f"Статус: {deal.status.value}",
        reply_markup=buyer_pending_keyboard(deal.deal_id),
    )
    await callback.answer("Заявка отправлена продавцу")
    notifier = NotificationService(callback.bot)
    await notifier.notify_new_deal_request(
        seller_id=seller_id,
        deal_id=deal.deal_id,
        service_title=service.title,
        amount=service.price,
        payment_method=payment_method,
        reply_markup=seller_pending_keyboard(deal.deal_id),
    )


@router.callback_query(F.data.regexp(r"^deal_view_\d+$"))
async def deal_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_view_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return

    deal = await DealRepo(session).get(deal_id)
    if not deal:
        await callback.answer("Сделка не найдена", show_alert=True)
        return
    if callback.from_user.id not in {deal.buyer_id, deal.seller_id}:
        await callback.answer("Нет доступа к сделке", show_alert=True)
        return

    text = await _format_deal_text(session, deal)
    kb = _deal_actions_keyboard(deal, callback.from_user.id)
    await _safe_edit_text(callback, text, kb)
    await callback.answer()


@router.callback_query(F.data.regexp(r"^deal_accept_\d+$"))
async def deal_accept(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_accept_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return
    escrow = EscrowService(session)
    try:
        deal = await escrow.accept_deal(deal_id, callback.from_user.id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        text = await _format_deal_text(session, deal)
        await _safe_edit_text(
            callback,
            text,
            reply_markup=seller_work_keyboard(deal_id),
        )
    await callback.answer("Сделка принята")
    notifier = NotificationService(callback.bot)
    await notifier.notify_deal_accepted(
        buyer_id=deal.buyer_id,
        deal_id=deal.deal_id,
        reply_markup=deal_back_keyboard(),
    )


@router.callback_query(F.data.regexp(r"^deal_start_\d+$"))
async def deal_start(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_start_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return
    escrow = EscrowService(session)
    try:
        deal = await escrow.start_execution(deal_id, callback.from_user.id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        text = await _format_deal_text(session, deal)
        await _safe_edit_text(
            callback,
            text,
            reply_markup=seller_work_keyboard(deal.deal_id),
        )
    await callback.answer("Статус: IN_PROGRESS")


@router.callback_query(F.data.regexp(r"^deal_reject_\d+$"))
async def deal_reject(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_reject_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return
    escrow = EscrowService(session)
    try:
        deal = await escrow.reject_pending(deal_id, callback.from_user.id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        text = await _format_deal_text(session, deal)
        await _safe_edit_text(callback, text, deal_back_keyboard())
    await callback.answer("Заявка отклонена")
    notifier = NotificationService(callback.bot)
    await notifier.notify_deal_rejected(deal.buyer_id, deal.deal_id)


@router.callback_query(F.data.regexp(r"^deal_cancel_\d+$"))
async def deal_cancel(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_cancel_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return
    escrow = EscrowService(session)
    try:
        deal = await escrow.cancel_pending(deal_id, callback.from_user.id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        text = await _format_deal_text(session, deal)
        await _safe_edit_text(callback, text, deal_back_keyboard())
    await callback.answer("Сделка отменена")
    notifier = NotificationService(callback.bot)
    await notifier.notify_deal_cancelled_by_buyer(deal.seller_id, deal.deal_id)


@router.callback_query(F.data.regexp(r"^deal_deliver_\d+$"))
async def deal_deliver_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_deliver_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return

    await state.set_state(DealFSM.waiting_delivery_links)
    await state.update_data(delivery_deal_id=deal_id)
    await callback.message.edit_text(
        "Отправь ссылки-доказательства через пробел или запятую.\n"
        "Допустимы только https://t.me/...\n"
        "Можно написать <code>skip</code>, если без ссылок.",
        parse_mode="HTML",
        reply_markup=deal_back_keyboard(),
    )
    await callback.answer()


@router.message(DealFSM.waiting_delivery_links)
async def deal_deliver_finish(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not message.from_user or not message.text:
        return
    data = await state.get_data()
    deal_id = data.get("delivery_deal_id")
    if not isinstance(deal_id, int):
        await state.clear()
        await message.answer("Состояние доставки потеряно. Откройте сделку снова.")
        return

    links = _extract_links(message.text)
    for link in links:
        if not validate_tg_link(link):
            await fsm_reply(message, state, "Некорректная ссылка. Допустим только формат https://t.me/...")
            return

    escrow = EscrowService(session)
    try:
        deal = await escrow.mark_delivered(
            deal_id=deal_id,
            seller_id=message.from_user.id,
            evidence_links=links,
        )
    except ValueError as exc:
        await fsm_reply(message, state, str(exc), delete_user_msg=False)
        await state.clear()
        return

    await state.clear()
    await safe_delete(message)
    text = await _format_deal_text(session, deal)
    await message.answer(text, parse_mode="HTML", reply_markup=deal_back_keyboard())
    notifier = NotificationService(message.bot)
    await notifier.notify_deal_delivered(
        buyer_id=deal.buyer_id,
        deal_id=deal.deal_id,
        reply_markup=buyer_delivered_keyboard(deal.deal_id),
    )


@router.callback_query(F.data.regexp(r"^deal_confirm_\d+$"))
async def deal_confirm(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_confirm_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return

    escrow = EscrowService(session)
    try:
        deal = await escrow.complete_deal(deal_id=deal_id, buyer_id=callback.from_user.id, auto=False)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        text = await _format_deal_text(session, deal)
        await _safe_edit_text(
            callback,
            text + "\n\n⭐ Оцените сделку, чтобы обновить рейтинг проекта.",
            deal_completed_keyboard(deal.deal_id),
        )
    await callback.answer("Сделка завершена")
    notifier = NotificationService(callback.bot)
    await notifier.notify_deal_completed_to_seller(
        seller_id=deal.seller_id,
        deal_id=deal.deal_id,
    )


@router.callback_query(F.data.regexp(r"^deal_dispute_\d+$"))
async def deal_dispute(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data or not callback.message:
        return
    deal_id = _parse_id_from_callback(callback.data, "deal_dispute_")
    if deal_id is None:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return

    escrow = EscrowService(session)
    try:
        deal = await escrow.open_dispute(deal_id=deal_id, buyer_id=callback.from_user.id)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    text = await _format_deal_text(session, deal)
    await _safe_edit_text(
        callback,
        text + "\n\n⚠️ Спор открыт. Администратор рассмотрит ситуацию.",
        reply_markup=deal_back_keyboard(),
    )
    await callback.answer("Спор открыт")
    notifier = NotificationService(callback.bot)
    await notifier.notify_dispute_opened_to_admins(
        admin_ids=settings.admin_id_list,
        deal_id=deal.deal_id,
        buyer_id=deal.buyer_id,
        seller_id=deal.seller_id,
        amount=deal.amount,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=f"Открыть спор #{deal.deal_id}", callback_data=f"admin_dispute_{deal.deal_id}")]
            ]
        ),
    )
