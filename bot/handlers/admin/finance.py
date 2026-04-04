from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.deal import Deal, DealStatus
from bot.db.models.wallet import TransactionType, WalletTransaction
from bot.db.repositories.user_repo import UserRepo
from bot.db.repositories.wallet_repo import WalletRepo
from bot.keyboards.admin import admin_section_back_keyboard
from bot.utils.formatters import fmt_coin

from .common import require_admin_callback, require_admin_message

router = Router(name="admin_finance")

RATE_FIELDS = {
    "normal": "commission_normal",
    "pro": "commission_pro",
    "verified_pro": "commission_verified_pro",
    "check": "check_commission",
}


def _finance_text() -> str:
    return (
        "💰 <b>Финансы</b>\n\n"
        f"💱 Курс: 1 ⭐ = {settings.star_to_coin_rate} {settings.coin_name}\n\n"
        f"📊 <b>Комиссии со сделок:</b>\n"
        f"  Обычная: <b>{settings.commission_normal * 100:.0f}%</b> (normal)\n"
        f"  PRO: <b>{settings.commission_pro * 100:.0f}%</b> (pro)\n"
        f"  PRO + верифик.: <b>{settings.commission_verified_pro * 100:.0f}%</b> (verified_pro)\n"
        f"  Чеки: <b>{settings.check_commission * 100:.0f}%</b> (check)\n\n"
        "<b>Команды:</b>\n"
        "/admin_topup &lt;user_id&gt; &lt;amount&gt; [note] — пополнить баланс\n"
        "/admin_setrate &lt;key&gt; &lt;value&gt; — изменить комиссию\n"
        "  key: normal / pro / verified_pro / check\n"
        "  value: 0-1 (напр. 0.05 = 5%)\n"
        "/admin_stats [days] — статистика за N дней"
    )


@router.callback_query(F.data == "admin_panel_finance")
async def admin_panel_finance(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    await callback.message.edit_text(
        _finance_text(),
        parse_mode="HTML",
        reply_markup=admin_section_back_keyboard(),
    )
    await callback.answer()


@router.message(Command("admin_topup"))
async def cmd_admin_topup(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=3)
    if len(parts) < 3:
        await message.answer("Формат: /admin_topup user_id amount [note]")
        return
    try:
        user_id = int(parts[1])
    except ValueError:
        await message.answer("user_id должен быть числом.")
        return
    try:
        amount = Decimal(parts[2])
    except InvalidOperation:
        await message.answer("Некорректная сумма.")
        return
    if amount <= 0:
        await message.answer("Сумма должна быть больше 0.")
        return

    note = parts[3] if len(parts) > 3 else "Пополнение администратором"

    user = await UserRepo(session).get(user_id)
    if not user:
        await message.answer("Пользователь не найден.")
        return
    before = user.balance
    await UserRepo(session).update_balance(user_id, amount)
    await WalletRepo(session).create_tx(
        user_id=user_id,
        tx_type=TransactionType.DEPOSIT,
        amount=amount,
        balance_before=before,
        balance_after=before + amount,
        note=f"[ADMIN] {note}",
    )
    await message.answer(f"✅ Баланс пользователя {user_id} пополнен на {fmt_coin(amount)}.")


@router.message(Command("admin_setrate"))
async def cmd_admin_setrate(message: Message) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Формат: /admin_setrate normal|pro|verified_pro|check value")
        return
    key = parts[1].strip().lower()
    field = RATE_FIELDS.get(key)
    if not field:
        await message.answer("Неизвестный ключ ставки.")
        return
    try:
        value = Decimal(parts[2].strip())
    except InvalidOperation:
        await message.answer("Некорректное значение.")
        return
    if value < 0 or value >= 1:
        await message.answer("Ставка должна быть в диапазоне [0; 1).")
        return

    setattr(settings, field, value)
    await message.answer(f"✅ {key} обновлено: {value}")


@router.message(Command("admin_stats"))
async def cmd_admin_stats(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    days = 7
    if len(parts) > 1:
        try:
            days = max(1, min(365, int(parts[1])))
        except ValueError:
            await message.answer("days должен быть целым числом от 1 до 365.")
            return

    since = datetime.now(timezone.utc) - timedelta(days=days)
    deposit_sum = (
        await session.execute(
            select(func.coalesce(func.sum(WalletTransaction.amount), 0)).where(
                WalletTransaction.type == TransactionType.DEPOSIT,
                WalletTransaction.created_at >= since,
            )
        )
    ).scalar_one()
    withdrawal_sum = (
        await session.execute(
            select(func.coalesce(func.sum(-WalletTransaction.amount), 0)).where(
                WalletTransaction.type == TransactionType.WITHDRAWAL,
                WalletTransaction.amount < 0,
                WalletTransaction.created_at >= since,
            )
        )
    ).scalar_one()
    completed_count = int(
        (
            await session.execute(
                select(func.count()).select_from(Deal).where(
                    Deal.status == DealStatus.COMPLETED,
                    Deal.completed_at.is_not(None),
                    Deal.completed_at >= since,
                )
            )
        ).scalar_one()
        or 0
    )
    completed_volume = (
        await session.execute(
            select(func.coalesce(func.sum(Deal.amount), 0)).where(
                Deal.status == DealStatus.COMPLETED,
                Deal.completed_at.is_not(None),
                Deal.completed_at >= since,
            )
        )
    ).scalar_one()
    commission_sum = (
        await session.execute(
            select(func.coalesce(func.sum(Deal.commission), 0)).where(
                Deal.status == DealStatus.COMPLETED,
                Deal.completed_at.is_not(None),
                Deal.completed_at >= since,
            )
        )
    ).scalar_one()

    await message.answer(
        "📊 <b>Финансовая статистика</b>\n\n"
        f"Период: {days} дн.\n"
        f"Пополнения: {fmt_coin(deposit_sum)}\n"
        f"Выводы: {fmt_coin(withdrawal_sum)}\n"
        f"Завершено сделок: {completed_count}\n"
        f"Оборот по завершённым: {fmt_coin(completed_volume)}\n"
        f"Комиссия платформы: {fmt_coin(commission_sum)}",
        parse_mode="HTML",
    )
