from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.repositories.deal_repo import DealRepo
from bot.db.repositories.user_repo import UserRepo
from bot.services.escrow import EscrowService
from bot.services.notifications import NotificationService
from bot.utils.formatters import fmt_deal_card

router = Router(name="dispute")


def _is_admin(user_id: int) -> bool:
    return user_id in settings.admin_id_list


def _resolve_keyboard(deal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💸 Возврат покупателю",
                    callback_data=f"admin_resolve_{deal_id}_buyer",
                ),
                InlineKeyboardButton(
                    text="✅ В пользу продавца",
                    callback_data=f"admin_resolve_{deal_id}_seller",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⚖️ Частичный возврат",
                    callback_data=f"admin_partial_{deal_id}",
                ),
            ],
            [InlineKeyboardButton(text="◀️ К спорам", callback_data="admin_disputes_refresh")],
        ]
    )


def _partial_refund_keyboard(deal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="25%", callback_data=f"admin_partial_resolve_{deal_id}_25"),
                InlineKeyboardButton(text="50%", callback_data=f"admin_partial_resolve_{deal_id}_50"),
                InlineKeyboardButton(text="75%", callback_data=f"admin_partial_resolve_{deal_id}_75"),
            ],
            [InlineKeyboardButton(text="◀️ Назад к спору", callback_data=f"admin_dispute_{deal_id}")],
        ]
    )


def _admin_disputes_keyboard(disputed_ids: list[int]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for deal_id in disputed_ids[:20]:
        rows.append(
            [InlineKeyboardButton(text=f"Спор по сделке #{deal_id}", callback_data=f"admin_dispute_{deal_id}")]
        )
    rows.append([InlineKeyboardButton(text="♻️ Обновить", callback_data="admin_disputes_refresh")])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _format_deal_text(session: AsyncSession, deal) -> str:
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
        text += "\n\n📎 Доказательства:\n" + "\n".join(f"• {item}" for item in deal.evidence_links)
    return text


@router.message(Command("mydisputes"))
async def cmd_my_disputes(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    deals = await DealRepo(session).list_disputed(user_id=message.from_user.id, limit=20)
    if not deals:
        await message.answer("⚖️ У вас нет активных споров.")
        return
    await message.answer("⚖️ <b>Мои споры</b>", parse_mode="HTML")
    for deal in deals:
        text = await _format_deal_text(session, deal)
        await message.answer(text, parse_mode="HTML")


@router.message(Command("admin_disputes"))
async def cmd_admin_disputes(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    if not _is_admin(message.from_user.id):
        await message.answer("Недостаточно прав.")
        return

    deals = await DealRepo(session).list_disputed(limit=50)
    if not deals:
        await message.answer("⚖️ Активных споров нет.")
        return

    lines = []
    for deal in deals[:20]:
        lines.append(
            f"#{deal.deal_id} · buyer:{deal.buyer_id} · seller:{deal.seller_id} · amount:{deal.amount}"
        )

    await message.answer(
        "⚖️ <b>Активные споры</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=_admin_disputes_keyboard([deal.deal_id for deal in deals]),
    )


@router.callback_query(F.data == "admin_disputes_refresh")
async def admin_disputes_refresh(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    deals = await DealRepo(session).list_disputed(limit=50)
    if not deals:
        await callback.message.edit_text("⚖️ Активных споров нет.")
        await callback.answer()
        return

    lines = []
    for deal in deals[:20]:
        lines.append(
            f"#{deal.deal_id} · buyer:{deal.buyer_id} · seller:{deal.seller_id} · amount:{deal.amount}"
        )

    await callback.message.edit_text(
        "⚖️ <b>Активные споры</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=_admin_disputes_keyboard([deal.deal_id for deal in deals]),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_dispute_\d+$"))
async def admin_dispute_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        deal_id = int(callback.data.replace("admin_dispute_", ""))
    except ValueError:
        await callback.answer("Некорректный ID", show_alert=True)
        return

    deal = await DealRepo(session).get(deal_id)
    if not deal:
        await callback.answer("Сделка не найдена", show_alert=True)
        return
    if deal.status.value != "DISPUTED":
        await callback.answer("Сделка уже не в споре", show_alert=True)
        return

    text = await _format_deal_text(session, deal)
    await callback.message.edit_text(
        text + "\n\n⚖️ Режим рассмотрения спора",
        parse_mode="HTML",
        reply_markup=_resolve_keyboard(deal.deal_id),
    )
    await callback.answer()


async def _resolve_dispute(
    callback: CallbackQuery,
    session: AsyncSession,
    deal_id: int,
    winner: str,
) -> None:
    escrow = EscrowService(session)
    try:
        if winner == "buyer":
            deal = await escrow.resolve_dispute_to_buyer_refund(deal_id)
            decision_text = "Решение: возврат покупателю"
        elif winner == "seller":
            deal = await escrow.resolve_dispute_to_seller_complete(deal_id)
            decision_text = "Решение: в пользу продавца"
        else:
            await callback.answer("Некорректное решение", show_alert=True)
            return
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    if callback.message:
        text = await _format_deal_text(session, deal)
        await callback.message.edit_text(
            text + f"\n\n✅ {decision_text}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="◀️ К спорам", callback_data="admin_disputes_refresh")]]
            ),
        )

    notifier = NotificationService(callback.bot)
    await notifier.notify_dispute_result(
        buyer_id=deal.buyer_id,
        seller_id=deal.seller_id,
        deal_id=deal.deal_id,
        decision_text=decision_text,
    )

    await callback.answer("Спор рассмотрен")


@router.callback_query(F.data.regexp(r"^admin_resolve_\d+_(buyer|seller)$"))
async def admin_resolve_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data:
        return
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        payload = callback.data.replace("admin_resolve_", "")
        deal_raw, winner = payload.rsplit("_", 1)
        deal_id = int(deal_raw)
    except ValueError:
        await callback.answer("Некорректный формат решения", show_alert=True)
        return

    await _resolve_dispute(callback, session, deal_id, winner)


@router.message(Command("admin_resolve"))
async def admin_resolve_command(message: Message, session: AsyncSession) -> None:
    if not message.from_user or not message.text:
        return
    if not _is_admin(message.from_user.id):
        await message.answer("Недостаточно прав.")
        return

    parts = message.text.split()
    if len(parts) < 3:
        await message.answer("Формат: /admin_resolve <deal_id> <buyer|seller>")
        return

    try:
        deal_id = int(parts[1])
    except ValueError:
        await message.answer("deal_id должен быть числом")
        return
    winner = parts[2].strip().lower()
    if winner not in {"buyer", "seller"}:
        await message.answer("winner должен быть buyer или seller")
        return

    escrow = EscrowService(session)
    try:
        if winner == "buyer":
            deal = await escrow.resolve_dispute_to_buyer_refund(deal_id)
            decision_text = "Решение: возврат покупателю"
        else:
            deal = await escrow.resolve_dispute_to_seller_complete(deal_id)
            decision_text = "Решение: в пользу продавца"
    except ValueError as exc:
        await message.answer(str(exc))
        return

    text = await _format_deal_text(session, deal)
    await message.answer(text + f"\n\n✅ {decision_text}", parse_mode="HTML")
    notifier = NotificationService(message.bot)
    await notifier.notify_dispute_result(
        buyer_id=deal.buyer_id,
        seller_id=deal.seller_id,
        deal_id=deal.deal_id,
        decision_text=decision_text,
    )


# ────────── Частичный возврат ──────────

@router.callback_query(F.data.regexp(r"^admin_partial_\d+$"))
async def admin_partial_start(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    deal_id = int(callback.data.replace("admin_partial_", ""))
    deal = await DealRepo(session).get(deal_id)
    if not deal:
        await callback.answer("Сделка не найдена", show_alert=True)
        return
    if deal.status.value != "DISPUTED":
        await callback.answer("Сделка уже не в споре", show_alert=True)
        return

    text = await _format_deal_text(session, deal)
    await callback.message.edit_text(
        text + "\n\n⚖️ Выберите процент возврата покупателю:",
        parse_mode="HTML",
        reply_markup=_partial_refund_keyboard(deal_id),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_partial_resolve_\d+_\d+$"))
async def admin_partial_resolve(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    # admin_partial_resolve_{deal_id}_{percent}
    parts = callback.data.split("_")
    deal_id = int(parts[3])
    percent = int(parts[4])

    escrow = EscrowService(session)
    try:
        deal = await escrow.resolve_dispute_partial_refund(deal_id, percent)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    decision_text = f"Частичный возврат: {percent}% покупателю, {100 - percent}% продавцу (минус комиссия)"
    text = await _format_deal_text(session, deal)
    await callback.message.edit_text(
        text + f"\n\n✅ {decision_text}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="◀️ К спорам", callback_data="admin_disputes_refresh")]]
        ),
    )

    notifier = NotificationService(callback.bot)
    await notifier.notify_dispute_result(
        buyer_id=deal.buyer_id,
        seller_id=deal.seller_id,
        deal_id=deal.deal_id,
        decision_text=decision_text,
    )

    await callback.answer("Спор рассмотрен с частичным возвратом")
