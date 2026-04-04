from decimal import Decimal

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.wallet import TransactionType
from bot.db.repositories.user_repo import UserRepo
from bot.db.repositories.wallet_repo import WalletRepo
from bot.fsm.wallet import WalletFSM
from bot.services.antifrod import AntifrodService
from bot.services.notifications import NotificationService
from bot.utils.formatters import fmt_coin
from bot.utils.chat_cleanup import fsm_reply
from bot.utils.validators import validate_positive_decimal

router = Router(name="wallet")


def _wallet_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Пополнить", callback_data="wallet_topup"),
                InlineKeyboardButton(text="➖ Вывести", callback_data="wallet_withdraw"),
            ],
            [InlineKeyboardButton(text="📜 История", callback_data="wallet_history")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")],
        ]
    )


def _wallet_input_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="◀️ К кошельку", callback_data="wallet_refresh")]]
    )


def _wallet_overview_text(balance: Decimal, frozen_balance: Decimal) -> str:
    return (
        "💰 <b>Кошелёк</b>\n\n"
        f"Баланс: {fmt_coin(balance)}\n"
        f"Заморожено: {fmt_coin(frozen_balance)}\n\n"
        f"💱 Курс: 1 ⭐ = {settings.star_to_coin_rate} {settings.coin_name}\n"
        f"Минимальный вывод: {fmt_coin(settings.min_withdrawal)}"
    )


async def _get_or_create_user(session: AsyncSession, tg_user) -> tuple:
    users = UserRepo(session)
    user, _ = await users.get_or_create(
        user_id=tg_user.id,
        username=tg_user.username,
    )
    return users, user


async def _render_wallet_message(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    _, user = await _get_or_create_user(session, message.from_user)
    await message.answer(
        _wallet_overview_text(user.balance, user.frozen_balance),
        parse_mode="HTML",
        reply_markup=_wallet_keyboard(),
    )


async def _render_wallet_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    _, user = await _get_or_create_user(session, callback.from_user)
    await callback.message.edit_text(
        _wallet_overview_text(user.balance, user.frozen_balance),
        parse_mode="HTML",
        reply_markup=_wallet_keyboard(),
    )
    await callback.answer()


@router.message(Command("wallet"))
async def cmd_wallet(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _render_wallet_message(message, session)


@router.callback_query(F.data == "menu_wallet")
async def menu_wallet(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _render_wallet_callback(callback, session)


@router.callback_query(F.data == "wallet_refresh")
async def wallet_refresh(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _render_wallet_callback(callback, session)


# ────────── Пополнение (заявка → админам) ──────────

@router.callback_query(F.data == "wallet_topup")
async def wallet_topup_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.set_state(WalletFSM.waiting_topup_amount)
    await callback.message.edit_text(
        f"Введите сумму пополнения в звёздах ⭐\n"
        f"(1 ⭐ = {settings.star_to_coin_rate} {settings.coin_name})\n\n"
        f"После заявки свяжитесь с администрацией для оплаты.",
        reply_markup=_wallet_input_back_keyboard(),
    )
    await callback.answer()


@router.message(WalletFSM.waiting_topup_amount)
async def wallet_topup_finish(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user or not message.text:
        return
    amount_stars = validate_positive_decimal(message.text)
    if amount_stars is None:
        await fsm_reply(message, state, "Некорректная сумма. Введите положительное число.")
        return

    amount_coins = amount_stars * settings.star_to_coin_rate
    user_id = message.from_user.id
    username = message.from_user.username or str(user_id)

    from bot.utils.chat_cleanup import safe_delete
    await safe_delete(message)
    await state.clear()

    # Уведомляем админов о заявке на пополнение
    admin_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"✅ Подтвердить пополнение",
            callback_data=f"admin_confirm_topup_{user_id}_{amount_coins}",
        )],
    ])
    notifier = NotificationService(message.bot)
    for admin_id in settings.admin_id_list:
        await notifier._send(
            admin_id,
            f"📥 <b>Заявка на пополнение</b>\n\n"
            f"👤 @{username} (ID: {user_id})\n"
            f"⭐ Звёзды: {amount_stars}\n"
            f"💰 Сумма: {fmt_coin(amount_coins)}",
            reply_markup=admin_kb,
        )

    await message.answer(
        f"✅ Заявка на пополнение создана!\n\n"
        f"⭐ Звёзды: {amount_stars}\n"
        f"💰 В коинах: {fmt_coin(amount_coins)}\n\n"
        f"📩 Для оплаты свяжитесь с владельцами:\n"
        f"{settings.owner_contacts}",
        reply_markup=_wallet_input_back_keyboard(),
    )



@router.callback_query(F.data.regexp(r"^admin_confirm_topup_\d+_\d+"))
async def admin_confirm_topup(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data or not callback.message:
        return
    if callback.from_user.id not in settings.admin_id_list:
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    parts = callback.data.split("_")
    # admin_confirm_topup_{user_id}_{amount}
    user_id = int(parts[3])
    amount = Decimal(parts[4])

    user = await UserRepo(session).get(user_id)
    if not user:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    before = user.balance
    await UserRepo(session).update_balance(user_id, amount)
    await WalletRepo(session).create_tx(
        user_id=user_id,
        tx_type=TransactionType.DEPOSIT,
        amount=amount,
        balance_before=before,
        balance_after=before + amount,
        note=f"[ADMIN] Пополнение подтверждено @{callback.from_user.username or callback.from_user.id}",
    )

    await callback.message.edit_text(
        callback.message.text + f"\n\n✅ Подтверждено администратором @{callback.from_user.username or callback.from_user.id}",
        parse_mode="HTML",
    )
    await callback.answer("Баланс пополнен!")

    # Уведомляем пользователя
    notifier = NotificationService(callback.bot)
    await notifier.notify_balance_topped_up(
        user_id=user_id,
        amount=amount,
        balance_after=before + amount,
    )


# ────────── Вывод (заявка → админам, мин. 100) ──────────

@router.callback_query(F.data == "wallet_withdraw")
async def wallet_withdraw_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.set_state(WalletFSM.waiting_withdraw_amount)
    await callback.message.edit_text(
        f"Введите сумму вывода в {settings.coin_name}.\n"
        f"Минимум: {fmt_coin(settings.min_withdrawal)}\n\n"
        f"После заявки администрация обработает вывод вручную.",
        parse_mode="HTML",
        reply_markup=_wallet_input_back_keyboard(),
    )
    await callback.answer()


@router.message(WalletFSM.waiting_withdraw_amount)
async def wallet_withdraw_finish(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user or not message.text:
        return
    amount = validate_positive_decimal(message.text)
    if amount is None:
        await fsm_reply(message, state, "Некорректная сумма. Введите положительное число.")
        return
    if amount < settings.min_withdrawal:
        await fsm_reply(message, state, f"Минимальный вывод: {fmt_coin(settings.min_withdrawal)}.")
        return

    antifrod = AntifrodService(session)
    withdraw_decision = await antifrod.check_withdrawal(
        user_id=message.from_user.id,
        amount=amount,
    )
    if not withdraw_decision.allowed:
        await message.answer(withdraw_decision.message)
        return

    users, user = await _get_or_create_user(session, message.from_user)
    if user.balance < amount:
        await fsm_reply(message, state, "Недостаточно средств для вывода.")
        return

    # Замораживаем средства до подтверждения админом
    wallet = WalletRepo(session)
    before = user.balance
    await users.freeze(message.from_user.id, amount)
    await wallet.create_tx(
        user_id=user.user_id,
        tx_type=TransactionType.WITHDRAWAL,
        amount=-amount,
        balance_before=before,
        balance_after=before - amount,
        note="Заявка на вывод (средства заморожены)",
    )

    from bot.utils.chat_cleanup import safe_delete as _sd
    await _sd(message)
    await state.clear()

    user_id = message.from_user.id
    username = message.from_user.username or str(user_id)
    amount_stars = amount / settings.star_to_coin_rate

    # Уведомляем админов
    admin_kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✅ Подтвердить вывод",
                callback_data=f"admin_confirm_withdraw_{user_id}_{amount}",
            ),
            InlineKeyboardButton(
                text="❌ Отклонить",
                callback_data=f"admin_reject_withdraw_{user_id}_{amount}",
            ),
        ],
    ])
    notifier = NotificationService(message.bot)
    for admin_id in settings.admin_id_list:
        await notifier._send(
            admin_id,
            f"📤 <b>Заявка на вывод</b>\n\n"
            f"👤 @{username} (ID: {user_id})\n"
            f"💰 Сумма: {fmt_coin(amount)}\n"
            f"⭐ В звёздах: ~{amount_stars:.1f}",
            reply_markup=admin_kb,
        )

    await message.answer(
        f"✅ Заявка на вывод создана!\n\n"
        f"💰 Сумма: {fmt_coin(amount)}\n"
        f"⭐ В звёздах: ~{amount_stars:.1f}\n\n"
        f"Средства заморожены до обработки.\n"
        f"📩 По вопросам: {settings.owner_contacts}",
        reply_markup=_wallet_input_back_keyboard(),
    )


@router.callback_query(F.data.regexp(r"^admin_confirm_withdraw_\d+_\d+"))
async def admin_confirm_withdraw(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data or not callback.message:
        return
    if callback.from_user.id not in settings.admin_id_list:
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    parts = callback.data.split("_")
    user_id = int(parts[3])
    amount = Decimal(parts[4])

    user = await UserRepo(session).get(user_id)
    if not user:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    if user.frozen_balance < amount:
        await callback.answer("Недостаточно замороженных средств", show_alert=True)
        return

    await UserRepo(session).release_frozen(user_id, amount)

    await callback.message.edit_text(
        callback.message.text + f"\n\n✅ Вывод подтверждён @{callback.from_user.username or callback.from_user.id}",
        parse_mode="HTML",
    )
    await callback.answer("Вывод подтверждён!")

    notifier = NotificationService(callback.bot)
    await notifier._send(
        user_id,
        f"✅ <b>Вывод подтверждён</b>\n\n"
        f"Сумма: {fmt_coin(amount)}\n"
        f"Администрация обработала ваш запрос.",
    )


@router.callback_query(F.data.regexp(r"^admin_reject_withdraw_\d+_\d+"))
async def admin_reject_withdraw(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.data or not callback.message:
        return
    if callback.from_user.id not in settings.admin_id_list:
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    parts = callback.data.split("_")
    user_id = int(parts[3])
    amount = Decimal(parts[4])

    user = await UserRepo(session).get(user_id)
    if not user:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    # Возвращаем замороженные средства
    await UserRepo(session).unfreeze(user_id, amount)
    await WalletRepo(session).create_tx(
        user_id=user_id,
        tx_type=TransactionType.REFUND,
        amount=amount,
        balance_before=user.balance,
        balance_after=user.balance + amount,
        note="Отклонённый вывод — средства возвращены",
    )

    await callback.message.edit_text(
        callback.message.text + f"\n\n❌ Отклонено @{callback.from_user.username or callback.from_user.id}",
        parse_mode="HTML",
    )
    await callback.answer("Вывод отклонён, средства возвращены!")

    notifier = NotificationService(callback.bot)
    await notifier._send(
        user_id,
        f"❌ <b>Вывод отклонён</b>\n\n"
        f"Сумма: {fmt_coin(amount)}\n"
        f"Средства возвращены на ваш баланс.",
    )


# ────────── История ──────────

@router.callback_query(F.data == "wallet_history")
async def wallet_history(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    _, user = await _get_or_create_user(session, callback.from_user)
    txs = await WalletRepo(session).list_by_user(user.user_id, limit=15)
    if not txs:
        await callback.message.edit_text(
            "📜 История операций пуста.",
            reply_markup=_wallet_input_back_keyboard(),
        )
        await callback.answer()
        return

    from bot.utils.formatters import fmt_wallet_tx
    parts = ["📜 <b>История операций</b>"]
    for tx in txs:
        parts.append(
            fmt_wallet_tx(
                tx_type=tx.type.value,
                amount=tx.amount,
                balance_after=tx.balance_after,
                note=tx.note,
                created_at=tx.created_at,
            )
        )
    await callback.message.edit_text(
        "\n\n".join(parts),
        parse_mode="HTML",
        reply_markup=_wallet_input_back_keyboard(),
    )
    await callback.answer()
