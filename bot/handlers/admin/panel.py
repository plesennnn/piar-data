from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.deal import Deal, DealStatus
from bot.db.models.project import Project
from bot.db.models.service import Service
from bot.db.models.user import User
from bot.db.repositories.user_repo import UserRepo
from bot.keyboards.admin import admin_panel_keyboard
from bot.utils.formatters import fmt_coin

from .common import require_admin_callback, require_admin_message

router = Router(name="admin_panel")


async def _admin_dashboard_text(session: AsyncSession) -> str:
    now = datetime.now(timezone.utc)
    since_24h = now - timedelta(hours=24)

    users_total = int(
        (await session.execute(select(func.count()).select_from(User))).scalar_one() or 0
    )
    users_24h = int(
        (
            await session.execute(
                select(func.count()).select_from(User).where(User.created_at >= since_24h)
            )
        ).scalar_one()
        or 0
    )
    projects_active = int(
        (
            await session.execute(
                select(func.count()).select_from(Project).where(Project.is_active.is_(True))
            )
        ).scalar_one()
        or 0
    )
    services_active = int(
        (
            await session.execute(
                select(func.count()).select_from(Service).where(Service.is_active.is_(True))
            )
        ).scalar_one()
        or 0
    )
    disputed_total = int(
        (
            await session.execute(
                select(func.count()).select_from(Deal).where(Deal.status == DealStatus.DISPUTED)
            )
        ).scalar_one()
        or 0
    )
    deals_24h = int(
        (
            await session.execute(
                select(func.count()).select_from(Deal).where(Deal.created_at >= since_24h)
            )
        ).scalar_one()
        or 0
    )
    completed_volume_24h_raw = (
        await session.execute(
            select(func.coalesce(func.sum(Deal.amount), 0)).where(
                Deal.status == DealStatus.COMPLETED,
                Deal.completed_at.is_not(None),
                Deal.completed_at >= since_24h,
            )
        )
    ).scalar_one()

    admin_count = len(settings.admin_id_list)

    return (
        "🔧 <b>Админ-панель</b>\n\n"
        "📊 <b>Статистика:</b>\n"
        f"  👥 Пользователи: <b>{users_total}</b> (+{users_24h} за 24ч)\n"
        f"  📢 Активные проекты: <b>{projects_active}</b>\n"
        f"  📋 Активные услуги: <b>{services_active}</b>\n"
        f"  🤝 Сделки за 24ч: <b>{deals_24h}</b>\n"
        f"  ⚖️ Активные споры: <b>{disputed_total}</b>\n"
        f"  💰 Объём за 24ч: <b>{fmt_coin(completed_volume_24h_raw)}</b>\n"
        f"  👑 Админов: <b>{admin_count}</b>\n\n"
        "📋 <b>Команды:</b>\n\n"
        "<b>Споры и жалобы:</b>\n"
        "  /admin_disputes — список активных споров\n"
        "  /admin_resolve &lt;deal_id&gt; &lt;buyer|seller&gt; — решить спор\n"
        "  /admin_reports — список жалоб\n"
        "  /admin_appeals — апелляции\n\n"
        "<b>Пользователи:</b>\n"
        "  /admin_user &lt;user_id|@username&gt; — информация о пользователе\n"
        "  /admin_ban &lt;user_id&gt; &lt;hours|perm&gt; &lt;code&gt; [reason] — бан\n"
        "  /admin_unban &lt;user_id&gt; — разбанить пользователя\n"
        "  /admin_warn &lt;user_id&gt; &lt;code&gt; [reason] — предупреждение\n\n"
        "<b>Проекты:</b>\n"
        "  /admin_verify &lt;project_id&gt; [on|off] — верификация\n\n"
        "<b>Финансы:</b>\n"
        "  /admin_topup &lt;user_id&gt; &lt;amount&gt; [note] — пополнить баланс\n"
        "  /admin_setrate &lt;key&gt; &lt;value&gt; — изменить комиссию\n"
        "    key: normal (обычная 8%), pro (PRO 4%),\n"
        "    verified_pro (PRO+верифик. 3%), check (чеки 4%)\n"
        "    value: число от 0 до 1 (напр. 0.05 = 5%)\n"
        "  /admin_stats [days] — финансовая статистика\n\n"
        "<b>Управление:</b>\n"
        "  /admin_add &lt;user_id&gt; — добавить админа\n"
        "  /admin_remove &lt;user_id&gt; — удалить админа\n"
        "  /admin_list — список админов"
    )


@router.message(Command("admin_panel"))
async def cmd_admin_panel(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    text = await _admin_dashboard_text(session)
    await message.answer(text, parse_mode="HTML", reply_markup=admin_panel_keyboard())


@router.callback_query(F.data.in_({"menu_admin", "admin_panel_refresh"}))
async def admin_panel_refresh(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    text = await _admin_dashboard_text(session)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=admin_panel_keyboard())
    await callback.answer()


# ────────── Управление админами ──────────

@router.message(Command("admin_add"))
async def cmd_admin_add(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /admin_add <user_id>")
        return
    try:
        new_admin_id = int(parts[1].strip())
    except ValueError:
        await message.answer("user_id должен быть числом.")
        return

    if new_admin_id in settings.admin_id_list:
        await message.answer("Пользователь уже является админом.")
        return

    user = await UserRepo(session).get(new_admin_id)
    if not user:
        await message.answer("Пользователь не найден в базе. Убедитесь, что он запускал бота.")
        return

    # Добавляем в рантайм (при перезапуске нужно обновить .env)
    current = settings.admin_ids
    settings.admin_ids = f"{current},{new_admin_id}" if current else str(new_admin_id)

    username = f"@{user.username}" if user.username else str(new_admin_id)
    await message.answer(
        f"✅ {username} добавлен как админ.\n\n"
        f"⚠️ Для сохранения после перезапуска добавьте {new_admin_id} в ADMIN_IDS в .env"
    )


@router.message(Command("admin_remove"))
async def cmd_admin_remove(message: Message) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /admin_remove <user_id>")
        return
    try:
        remove_id = int(parts[1].strip())
    except ValueError:
        await message.answer("user_id должен быть числом.")
        return

    if remove_id not in settings.admin_id_list:
        await message.answer("Пользователь не является админом.")
        return

    if len(settings.admin_id_list) <= 1:
        await message.answer("Нельзя удалить последнего админа!")
        return

    ids = [x for x in settings.admin_id_list if x != remove_id]
    settings.admin_ids = ",".join(str(x) for x in ids)

    await message.answer(
        f"✅ Админ {remove_id} удалён.\n\n"
        f"⚠️ Для сохранения после перезапуска обновите ADMIN_IDS в .env"
    )


@router.message(Command("admin_list"))
async def cmd_admin_list(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return

    admin_ids = settings.admin_id_list
    if not admin_ids:
        await message.answer("Нет админов.")
        return

    user_repo = UserRepo(session)
    lines = ["👑 <b>Список админов:</b>\n"]
    for admin_id in admin_ids:
        user = await user_repo.get(admin_id)
        if user and user.username:
            lines.append(f"  • @{user.username} (ID: {admin_id})")
        else:
            lines.append(f"  • ID: {admin_id}")

    await message.answer("\n".join(lines), parse_mode="HTML")
