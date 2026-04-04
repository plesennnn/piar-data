from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.check import Check
from bot.db.models.wallet import TransactionType
from bot.db.repositories.check_repo import CheckRepo
from bot.db.repositories.user_repo import UserRepo
from bot.db.repositories.wallet_repo import WalletRepo
from bot.fsm.check import CheckFSM
from bot.keyboards.inline import back_keyboard, confirm_cancel_keyboard
from bot.services.checks import activate_check_by_code, calc_check_create_cost, extract_check_code
from bot.services.notifications import NotificationService
from bot.utils.formatters import fmt_coin, fmt_date
from bot.utils.chat_cleanup import fsm_reply, safe_delete
from bot.utils.validators import sanitize_text, validate_positive_decimal, validate_positive_int

router = Router(name="check")

_bot_username_cache: str | None = None


def _parse_check_id(data: str, prefix: str) -> int | None:
    if not data.startswith(prefix):
        return None
    try:
        return int(data.replace(prefix, "", 1))
    except ValueError:
        return None


def _check_link(bot_username: str, code: str) -> str:
    return f"https://t.me/{bot_username}?start=check_{code}"


async def _get_bot_username(bot) -> str:
    global _bot_username_cache
    if _bot_username_cache:
        return _bot_username_cache
    me = await bot.get_me()
    _bot_username_cache = me.username or ""
    return _bot_username_cache


def _is_expired(check: Check, now: datetime | None = None) -> bool:
    if check.expires_at is None:
        return False
    now = now or datetime.now(timezone.utc)
    return check.expires_at <= now


def _check_status_label(check: Check) -> str:
    if check.cancelled_at:
        return "❌ Отменён"
    if _is_expired(check):
        return "⌛ Истёк"
    if not check.is_active:
        return "✅ Завершён"
    return "🟢 Активен"


def _check_menu_keyboard(checks: list[Check]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="➕ Создать чек", callback_data="check_create_start"),
            InlineKeyboardButton(text="🎁 Активировать", callback_data="check_activate_prompt"),
        ],
    ]
    for check in checks[:8]:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"🎫 {check.code} ({check.used_activations}/{check.max_activations})",
                    callback_data=f"check_view_{check.check_id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="🔄 Обновить", callback_data="check_refresh")])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _check_detail_keyboard(
    check: Check,
    bot_username: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if check.is_active and not _is_expired(check):
        rows.append(
            [InlineKeyboardButton(text="🔗 Открыть ссылку", url=_check_link(bot_username, check.code))]
        )
    if check.is_active and check.used_activations < check.max_activations and not _is_expired(check):
        rows.append(
            [InlineKeyboardButton(text="❌ Отменить чек", callback_data=f"check_cancel_{check.check_id}")]
        )
    rows.append([InlineKeyboardButton(text="◀️ К чекам", callback_data="check_refresh")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _fmt_check_row(check: Check) -> str:
    return (
        f"• <code>{check.code}</code> · {_check_status_label(check)}\n"
        f"  {check.used_activations}/{check.max_activations} активаций · "
        f"{fmt_coin(check.amount_per_activation)}"
    )


def _fmt_check_detail(check: Check, bot_username: str) -> str:
    remaining = max(check.max_activations - check.used_activations, 0)
    base_total = check.amount_per_activation * Decimal(check.max_activations)
    lines = [
        "🎫 <b>Чек</b>",
        f"Код: <code>{check.code}</code>",
        f"Статус: {_check_status_label(check)}",
        f"Сумма активации: {fmt_coin(check.amount_per_activation)}",
        f"Активации: {check.used_activations}/{check.max_activations}",
        f"Остаток активаций: {remaining}",
        f"Общий номинал: {fmt_coin(base_total)}",
        f"Комиссия при создании: {fmt_coin(check.commission_paid)}",
        f"Создан: {fmt_date(check.created_at)}",
        f"Истекает: {fmt_date(check.expires_at)}",
        f"Ссылка: {_check_link(bot_username, check.code)}",
    ]
    if check.description:
        lines.extend(["", f"📝 {check.description}"])
    return "\n".join(lines)


async def _get_or_create_user(session: AsyncSession, tg_user) -> tuple:
    users = UserRepo(session)
    user, _ = await users.get_or_create(user_id=tg_user.id, username=tg_user.username)
    return users, user


async def _render_checks_message(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    checks = await CheckRepo(session).list_by_creator(message.from_user.id, limit=20)
    rows = [_fmt_check_row(check) for check in checks] if checks else ["У вас пока нет чеков."]
    await message.answer(
        "🎫 <b>Чеки</b>\n\n" + "\n".join(rows),
        parse_mode="HTML",
        reply_markup=_check_menu_keyboard(checks),
    )


async def _render_checks_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    checks = await CheckRepo(session).list_by_creator(callback.from_user.id, limit=20)
    rows = [_fmt_check_row(check) for check in checks] if checks else ["У вас пока нет чеков."]
    try:
        await callback.message.edit_text(
            "🎫 <b>Чеки</b>\n\n" + "\n".join(rows),
            parse_mode="HTML",
            reply_markup=_check_menu_keyboard(checks),
        )
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise
    await callback.answer()


@router.message(Command("check"))
async def cmd_check(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _render_checks_message(message, session)


@router.message(Command("check_activate"))
async def cmd_check_activate(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        await message.answer("Использование: /check_activate CODE")
        return

    code = extract_check_code(args[1])
    if not code:
        await message.answer("Некорректный код. Пример: /check_activate ABCD1234")
        return

    try:
        activation = await activate_check_by_code(
            session=session,
            user_id=message.from_user.id,
            username=message.from_user.username,
            code=code,
        )
    except ValueError as exc:
        await fsm_reply(message, state, str(exc))
        return

    await safe_delete(message)
    notifier = NotificationService(message.bot)
    await notifier.notify_check_activated_progress(
        creator_id=activation.creator_id,
        check_code=activation.check_code,
        activator_id=activation.activator_id,
        activator_username=activation.activator_username,
        amount=activation.amount,
        used_activations=activation.used_activations,
        max_activations=activation.max_activations,
    )
    await state.clear()
    await message.answer(
        f"✅ Чек активирован!\n\nЧек #{activation.check_id}\nЗачислено: {fmt_coin(activation.amount)}",
        reply_markup=back_keyboard("check_refresh"),
    )


@router.callback_query(F.data == "menu_checks")
async def menu_checks(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _render_checks_callback(callback, session)


@router.callback_query(F.data == "check_refresh")
async def check_refresh(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await _render_checks_callback(callback, session)


@router.callback_query(F.data == "check_create_start")
async def check_create_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await state.set_state(CheckFSM.waiting_amount)
    await callback.message.edit_text(
        "Введите сумму одной активации (положительное число):",
        reply_markup=back_keyboard("check_refresh"),
    )
    await callback.answer()


@router.message(CheckFSM.waiting_amount)
async def check_create_amount(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    amount = validate_positive_decimal(message.text)
    if amount is None:
        await fsm_reply(message, state, "Некорректная сумма. Введите положительное число.")
        return
    await state.update_data(amount_per_activation=str(amount))
    await state.set_state(CheckFSM.waiting_max_activations)
    await fsm_reply(message, state, "Введите количество активаций (целое число):")


@router.message(CheckFSM.waiting_max_activations)
async def check_create_max_activations(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    count = validate_positive_int(message.text)
    if count is None or count > 100_000:
        await fsm_reply(message, state, "Введите корректное число от 1 до 100000.")
        return
    await state.update_data(max_activations=count)
    await state.set_state(CheckFSM.waiting_description)
    await fsm_reply(message, state, "Введите описание чека или «пропустить»:")


@router.message(CheckFSM.waiting_description)
async def check_create_description(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    text = message.text.strip()
    description: str | None = None
    if text.lower() not in {"пропустить", "skip", "-"}:
        description = sanitize_text(text, max_length=500)
    await state.update_data(description=description)
    await state.set_state(CheckFSM.waiting_expires_hours)
    await fsm_reply(message, state,
        "Введите срок действия в часах (например, 72) или «без срока»:",
    )


@router.message(CheckFSM.waiting_expires_hours)
async def check_create_expires(message: Message, state: FSMContext) -> None:
    if not message.text:
        return

    raw = message.text.strip().lower()
    expires_hours: int | None
    if raw in {"без", "без срока", "none", "skip", "пропустить", "-", "0"}:
        expires_hours = None
    else:
        expires_hours = validate_positive_int(raw)
        if expires_hours is None or expires_hours > 24 * 365:
            await fsm_reply(message, state, "Введите корректный срок от 1 до 8760 часов или «без срока».")
            return

    data = await state.get_data()
    try:
        amount = Decimal(str(data["amount_per_activation"]))
        max_activations = int(data["max_activations"])
    except (KeyError, ValueError, InvalidOperation):
        await state.clear()
        await message.answer("Не удалось собрать данные. Начните заново: /check")
        return

    base_total, commission, debit_total = calc_check_create_cost(amount, max_activations)
    expires_text = "без срока" if expires_hours is None else f"{expires_hours}ч"
    description = data.get("description") or "—"
    preview = (
        "🎫 <b>Новый чек</b>\n\n"
        f"Сумма активации: {fmt_coin(amount)}\n"
        f"Количество активаций: {max_activations}\n"
        f"Описание: {description}\n"
        f"Срок действия: {expires_text}\n\n"
        f"Номинал: {fmt_coin(base_total)}\n"
        f"Комиссия ({settings.check_commission * 100}%): {fmt_coin(commission)}\n"
        f"К списанию: <b>{fmt_coin(debit_total)}</b>"
    )
    await state.update_data(expires_hours=expires_hours)
    await state.set_state(CheckFSM.confirm_create)
    await fsm_reply(message, state,
        preview,
        parse_mode="HTML",
        reply_markup=confirm_cancel_keyboard("checkcreate"),
    )


@router.callback_query(F.data == "checkcreate_cancel")
async def check_create_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await callback.message.edit_text(
        "Создание чека отменено.",
        reply_markup=back_keyboard("check_refresh"),
    )
    await callback.answer()


@router.callback_query(CheckFSM.confirm_create, F.data == "checkcreate_confirm")
async def check_create_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.from_user or not callback.message:
        return

    data = await state.get_data()
    try:
        amount = Decimal(str(data["amount_per_activation"]))
        max_activations = int(data["max_activations"])
    except (KeyError, ValueError, InvalidOperation):
        await state.clear()
        await callback.message.edit_text("Ошибка данных. Запустите создание чека заново: /check")
        await callback.answer()
        return

    expires_hours_raw = data.get("expires_hours")
    expires_hours = int(expires_hours_raw) if expires_hours_raw is not None else None
    expires_at = (
        datetime.now(timezone.utc) + timedelta(hours=expires_hours)
        if expires_hours is not None
        else None
    )

    users, user = await _get_or_create_user(session, callback.from_user)
    base_total, commission, debit_total = calc_check_create_cost(amount, max_activations)
    if user.balance < debit_total:
        await callback.answer(
            f"Недостаточно средств. Нужно {fmt_coin(debit_total)}.",
            show_alert=True,
        )
        return

    check = await CheckRepo(session).create(
        creator_id=user.user_id,
        amount_per_activation=amount,
        max_activations=max_activations,
        commission_paid=commission,
        description=data.get("description"),
        expires_at=expires_at,
    )
    balance_before = user.balance
    await users.update_balance(user.user_id, -debit_total)
    await WalletRepo(session).create_tx(
        user_id=user.user_id,
        tx_type=TransactionType.CHECK_CREATE,
        amount=-debit_total,
        balance_before=balance_before,
        balance_after=balance_before - debit_total,
        related_check_id=check.check_id,
        note=(
            f"Создание чека {check.code}: номинал {fmt_coin(base_total)}, "
            f"комиссия {fmt_coin(commission)}"
        ),
    )

    bot_username = await _get_bot_username(callback.bot)
    await state.clear()
    await callback.message.edit_text(
        "✅ Чек создан.\n\n"
        f"Код: <code>{check.code}</code>\n"
        f"Ссылка: {_check_link(bot_username, check.code)}\n"
        f"Списано: {fmt_coin(debit_total)}\n"
        f"Остаток: {fmt_coin(balance_before - debit_total)}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔗 Открыть ссылку", url=_check_link(bot_username, check.code))],
                [InlineKeyboardButton(text="◀️ К чекам", callback_data="check_refresh")],
            ]
        ),
    )
    await callback.answer("Чек создан")


@router.callback_query(F.data.regexp(r"^check_view_\d+$"))
async def check_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    check_id = _parse_check_id(callback.data, "check_view_")
    if check_id is None:
        await callback.answer("Некорректный ID чека", show_alert=True)
        return

    repo = CheckRepo(session)
    check = await repo.get(check_id, for_update=True)
    if not check or check.creator_id != callback.from_user.id:
        await callback.answer("Чек не найден", show_alert=True)
        return
    if check.is_active and _is_expired(check):
        check.is_active = False

    bot_username = await _get_bot_username(callback.bot)
    await callback.message.edit_text(
        _fmt_check_detail(check, bot_username),
        parse_mode="HTML",
        reply_markup=_check_detail_keyboard(check, bot_username),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^check_cancel_\d+$"))
async def check_cancel(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    check_id = _parse_check_id(callback.data, "check_cancel_")
    if check_id is None:
        await callback.answer("Некорректный ID чека", show_alert=True)
        return

    repo = CheckRepo(session)
    check = await repo.get(check_id, for_update=True)
    if not check or check.creator_id != callback.from_user.id:
        await callback.answer("Чек не найден", show_alert=True)
        return
    if not check.is_active:
        await callback.answer("Чек уже неактивен.", show_alert=True)
        return

    refund = await repo.cancel(check_id)
    if refund > 0:
        user = await UserRepo(session).get(callback.from_user.id)
        if user:
            balance_before = user.balance
            await UserRepo(session).update_balance(user.user_id, refund)
            await WalletRepo(session).create_tx(
                user_id=user.user_id,
                tx_type=TransactionType.REFUND,
                amount=refund,
                balance_before=balance_before,
                balance_after=balance_before + refund,
                related_check_id=check.check_id,
                note=f"Возврат остатка по чеку {check.code}",
            )

    bot_username = await _get_bot_username(callback.bot)
    updated = await repo.get(check_id)
    if not updated:
        await callback.answer("Чек не найден", show_alert=True)
        return

    await callback.message.edit_text(
        _fmt_check_detail(updated, bot_username)
        + f"\n\n💸 Возвращено: {fmt_coin(refund)}",
        parse_mode="HTML",
        reply_markup=_check_detail_keyboard(updated, bot_username),
    )
    await callback.answer("Чек отменён")


@router.callback_query(F.data == "check_activate_prompt")
async def check_activate_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.set_state(CheckFSM.waiting_activation_code)
    await callback.message.edit_text(
        "Введите код чека (например ABCD1234) или вставьте ссылку t.me/...start=check_CODE.",
        reply_markup=back_keyboard("check_refresh"),
    )
    await callback.answer()


@router.message(CheckFSM.waiting_activation_code)
async def check_activate_from_state(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not message.from_user or not message.text:
        return
    code = extract_check_code(message.text)
    if not code:
        await fsm_reply(message, state, "Не удалось распознать код. Введите ABCD1234 или check_ABCD1234.")
        return

    try:
        activation = await activate_check_by_code(
            session=session,
            user_id=message.from_user.id,
            username=message.from_user.username,
            code=code,
        )
    except ValueError as exc:
        await fsm_reply(message, state, str(exc))
        return

    await safe_delete(message)
    notifier = NotificationService(message.bot)
    await notifier.notify_check_activated_progress(
        creator_id=activation.creator_id,
        check_code=activation.check_code,
        activator_id=activation.activator_id,
        activator_username=activation.activator_username,
        amount=activation.amount,
        used_activations=activation.used_activations,
        max_activations=activation.max_activations,
    )
    await state.clear()
    await message.answer(
        "✅ Чек активирован!\n\n"
        f"Чек #{activation.check_id}\n"
        f"Зачислено: {fmt_coin(activation.amount)}",
        reply_markup=back_keyboard("check_refresh"),
    )

