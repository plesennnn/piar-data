from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.ban import InitiatedBy, TargetType, ViolationType
from bot.db.repositories.ban_repo import BanRepo
from bot.db.repositories.user_repo import UserRepo
from bot.keyboards.admin import admin_section_back_keyboard, admin_user_actions_keyboard
from bot.utils.formatters import fmt_coin, fmt_date
from bot.utils.validators import (
    external_target_id_from_username,
    normalize_username,
    validate_tg_username,
)

from .common import require_admin_callback, require_admin_message

router = Router(name="admin_users")


def _parse_violation(raw: str) -> ViolationType | None:
    value = raw.strip().upper()
    try:
        return ViolationType(value)
    except ValueError:
        return None


async def _resolve_admin_user_target(session: AsyncSession, raw: str) -> tuple[int, str, bool]:
    value = raw.strip()
    users = UserRepo(session)
    if validate_tg_username(value):
        username = normalize_username(value)
        user = await users.get_by_username(username)
        if user:
            return user.user_id, f"@{user.username or username}", True
        return external_target_id_from_username(username), f"@{username} (внешний)", False
    try:
        user_id = int(value)
    except ValueError:
        raise ValueError("Некорректная цель. Используйте user_id или @username.")
    user = await users.get(user_id)
    if user and user.username:
        return user_id, f"@{user.username} ({user_id})", True
    return user_id, f"ID {user_id}", user is not None


@router.callback_query(F.data == "admin_panel_users")
async def admin_panel_users(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    await callback.message.edit_text(
        "👤 <b>Пользователи</b>\n\n"
        "Команды:\n"
        "/admin_user user_id\n"
        "/admin_ban user_id hours|perm violation_code [reason]\n"
        "/admin_warn user_id violation_code [reason]\n"
        "/admin_unban user_id",
        parse_mode="HTML",
        reply_markup=admin_section_back_keyboard(),
    )
    await callback.answer()


@router.message(Command("admin_user"))
async def cmd_admin_user(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /admin_user user_id|@username")
        return
    try:
        user_id, target_label, internal = await _resolve_admin_user_target(session, parts[1])
    except ValueError as exc:
        await message.answer(str(exc))
        return

    user = await UserRepo(session).get(user_id) if internal else None

    bans = await BanRepo(session).list_bans_for_target(
        target_id=user_id,
        target_type=TargetType.USER,
        limit=5,
    )
    bans_text = "\n".join(
        f"• #{ban.ban_id} {ban.violation_type.value} ({fmt_date(ban.created_at)})"
        for ban in bans
    ) if bans else "—"

    if user:
        ban_until = user.ban_until
        if ban_until and ban_until.tzinfo is None:
            ban_until = ban_until.replace(tzinfo=timezone.utc)
        status = "PERM_BAN" if user.is_banned_permanent else (
            f"ban until {fmt_date(ban_until)}"
            if ban_until and ban_until > datetime.now(timezone.utc)
            else "active"
        )
        text = (
            f"👤 <b>User {user.user_id}</b>\n\n"
            f"Username: @{user.username or '—'}\n"
            f"Status: <b>{status}</b>\n"
            f"Balance: {fmt_coin(user.balance)}\n"
            f"Frozen: {fmt_coin(user.frozen_balance)}\n"
            f"Deals: {user.completed_deals}\n"
            f"Disputes: {user.dispute_count}\n"
            f"Created: {fmt_date(user.created_at)}\n\n"
            f"Последние баны/варны:\n{bans_text}"
        )
        await message.answer(
            text,
            parse_mode="HTML",
            reply_markup=admin_user_actions_keyboard(user.user_id),
        )
        return

    text = (
        f"👤 <b>{target_label}</b>\n\n"
        "Статус: <b>внешний пользователь (не зарегистрирован в боте)</b>\n"
        f"Внутренний target_id: <code>{user_id}</code>\n\n"
        f"Записи в реестре:\n{bans_text}"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=admin_section_back_keyboard())


@router.callback_query(F.data.regexp(r"^admin_warn_help_\d+$"))
async def admin_warn_help(callback: CallbackQuery) -> None:
    if not callback.message or not callback.data:
        return
    if not await require_admin_callback(callback):
        return
    user_id = int(callback.data.replace("admin_warn_help_", ""))
    await callback.message.edit_text(
        f"⚠️ Для предупреждения пользователя {user_id} используйте:\n"
        f"/admin_warn {user_id} DEAL_FRAUD Краткая причина",
        reply_markup=admin_section_back_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_ban_help_\d+$"))
async def admin_ban_help(callback: CallbackQuery) -> None:
    if not callback.message or not callback.data:
        return
    if not await require_admin_callback(callback):
        return
    user_id = int(callback.data.replace("admin_ban_help_", ""))
    await callback.message.edit_text(
        f"⛔ Для бана пользователя {user_id} используйте:\n"
        f"/admin_ban {user_id} 72 DEAL_FRAUD Причина\n"
        f"или\n"
        f"/admin_ban {user_id} perm DEAL_FRAUD Причина",
        reply_markup=admin_section_back_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_unban_\d+$"))
async def admin_unban_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data or not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    user_id = int(callback.data.replace("admin_unban_", ""))
    await UserRepo(session).unban_user(user_id)
    await callback.message.edit_text(
        f"✅ Пользователь {user_id} разбанен.",
        reply_markup=admin_section_back_keyboard(),
    )
    await callback.answer("Разбанено")


@router.message(Command("admin_unban"))
async def cmd_admin_unban(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /admin_unban user_id")
        return
    try:
        user_id = int(parts[1])
    except ValueError:
        await message.answer("user_id должен быть числом.")
        return
    await UserRepo(session).unban_user(user_id)
    await message.answer(f"✅ Пользователь {user_id} разбанен.")


@router.message(Command("admin_warn"))
async def cmd_admin_warn(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=3)
    if len(parts) < 3:
        await message.answer("Формат: /admin_warn user_id|@username violation_code [reason]")
        return
    try:
        user_id, target_label, _ = await _resolve_admin_user_target(session, parts[1])
    except ValueError as exc:
        await message.answer(str(exc))
        return
    violation = _parse_violation(parts[2])
    if not violation:
        await message.answer("Некорректный violation_code.")
        return
    reason = parts[3] if len(parts) > 3 else "Предупреждение администратора"

    await BanRepo(session).create_ban(
        target_type=TargetType.USER,
        target_id=user_id,
        violation_type=violation,
        initiated_by=InitiatedBy.ADMIN,
        admin_id=message.from_user.id if message.from_user else None,
        reason_text=f"[WARN] {reason}",
        is_permanent=False,
        ban_until=None,
        appeal_allowed=True,
    )
    await message.answer(f"⚠️ Цели {target_label} выдано предупреждение ({violation.value}).")


@router.message(Command("admin_ban"))
async def cmd_admin_ban(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=4)
    if len(parts) < 4:
        await message.answer("Формат: /admin_ban user_id|@username hours|perm violation_code [reason]")
        return
    try:
        user_id, target_label, internal = await _resolve_admin_user_target(session, parts[1])
    except ValueError as exc:
        await message.answer(str(exc))
        return

    duration_raw = parts[2].strip().lower()
    violation = _parse_violation(parts[3])
    if not violation:
        await message.answer("Некорректный violation_code.")
        return
    reason = parts[4] if len(parts) > 4 else "Блокировка администратором"

    is_perm = duration_raw == "perm"
    ban_until = None
    if not is_perm:
        try:
            hours = Decimal(duration_raw)
            if hours <= 0:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            await message.answer("duration должен быть положительным числом часов или perm.")
            return
        ban_until = datetime.now(timezone.utc) + timedelta(hours=float(hours))

    if internal:
        await UserRepo(session).ban_user(user_id=user_id, until=ban_until, permanent=is_perm)
    await BanRepo(session).create_ban(
        target_type=TargetType.USER,
        target_id=user_id,
        violation_type=violation,
        initiated_by=InitiatedBy.ADMIN,
        admin_id=message.from_user.id if message.from_user else None,
        reason_text=reason,
        is_permanent=is_perm,
        ban_until=ban_until,
        appeal_allowed=True,
    )
    if is_perm:
        await message.answer(f"⛔ Цель {target_label} заблокирована навсегда.")
    else:
        await message.answer(f"⛔ Цель {target_label} заблокирована до {fmt_date(ban_until)}.")
