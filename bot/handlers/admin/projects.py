from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.project import Project
from bot.db.repositories.project_repo import ProjectRepo
from bot.keyboards.admin import admin_project_actions_keyboard, admin_section_back_keyboard
from bot.utils.formatters import fmt_date

from .common import require_admin_callback, require_admin_message

router = Router(name="admin_projects")


def _projects_keyboard(projects: list[Project]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for project in projects[:20]:
        badge = "✅" if project.is_verified else "🆕"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{badge} @{project.username} · {project.title}",
                    callback_data=f"admin_project_view_{project.project_id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_panel_projects")])
    rows.append([InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_refresh")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "admin_panel_projects")
async def admin_panel_projects(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message:
        return
    if not await require_admin_callback(callback):
        return

    projects = list(
        (
            await session.execute(
                select(Project)
                .where(Project.is_active.is_(True))
                .order_by(Project.is_verified.asc(), Project.created_at.desc())
                .limit(50)
            )
        ).scalars().all()
    )
    if not projects:
        await callback.message.edit_text(
            "📢 Проектов нет.",
            reply_markup=admin_section_back_keyboard(),
        )
        await callback.answer()
        return

    await callback.message.edit_text(
        "📢 <b>Проекты</b>\n\n"
        "Команда: /admin_verify project_id [on|off]",
        parse_mode="HTML",
        reply_markup=_projects_keyboard(projects),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_project_view_\d+$"))
async def admin_project_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data or not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    project_id = int(callback.data.replace("admin_project_view_", ""))
    project = await ProjectRepo(session).get(project_id)
    if not project:
        await callback.answer("Проект не найден.", show_alert=True)
        return

    text = (
        f"📢 <b>Проект #{project.project_id}</b>\n\n"
        f"Title: {project.title}\n"
        f"Username: @{project.username}\n"
        f"Owner: <code>{project.owner_id}</code>\n"
        f"Type: {project.type.value}\n"
        f"Verified: {'yes' if project.is_verified else 'no'}\n"
        f"Deals: {project.total_deals}\n"
        f"Rating: {project.avg_rating}\n"
        f"Created: {fmt_date(project.created_at)}"
    )
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=admin_project_actions_keyboard(project.project_id, project.is_verified),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_verify_\d+_(on|off)$"))
async def admin_verify_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data or not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    payload = callback.data.replace("admin_verify_", "")
    project_raw, action = payload.rsplit("_", 1)
    project_id = int(project_raw)
    project = await ProjectRepo(session).get(project_id)
    if not project:
        await callback.answer("Проект не найден.", show_alert=True)
        return

    if action == "on":
        await ProjectRepo(session).verify(project_id)
        text = f"✅ Проект #{project_id} верифицирован."
    else:
        await ProjectRepo(session).update_field(project_id, is_verified=False)
        text = f"❌ Верификация проекта #{project_id} снята."

    await callback.message.edit_text(text, reply_markup=admin_section_back_keyboard())
    await callback.answer("Сохранено")


@router.message(Command("admin_verify"))
async def cmd_admin_verify(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await message.answer("Формат: /admin_verify project_id [on|off]")
        return
    try:
        project_id = int(parts[1])
    except ValueError:
        await message.answer("project_id должен быть числом.")
        return
    action = parts[2].strip().lower() if len(parts) > 2 else "on"
    if action not in {"on", "off"}:
        await message.answer("action должен быть on или off.")
        return

    project = await ProjectRepo(session).get(project_id)
    if not project:
        await message.answer("Проект не найден.")
        return

    if action == "on":
        await ProjectRepo(session).verify(project_id)
        await message.answer(f"✅ Проект #{project_id} верифицирован.")
        return

    await ProjectRepo(session).update_field(project_id, is_verified=False)
    await message.answer(f"❌ Верификация проекта #{project_id} снята.")
