import logging

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.repositories.favorite_repo import FavoriteRepo
from bot.db.repositories.project_repo import ProjectRepo
from bot.db.repositories.service_repo import ServiceRepo
from bot.keyboards.inline import back_keyboard

logger = logging.getLogger(__name__)
router = Router(name="favorites")


@router.message(Command("favorites"))
async def cmd_favorites(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    await _show_favorites(message, session, message.from_user.id, edit=False)


@router.callback_query(F.data == "menu_favorites")
async def menu_favorites(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    await _show_favorites(callback, session, callback.from_user.id, edit=True)
    await callback.answer()


async def _show_favorites(target, session: AsyncSession, user_id: int, edit: bool) -> None:
    repo = FavoriteRepo(session)
    favs = await repo.list_by_user(user_id)

    if not favs:
        text = "⭐ <b>Избранное</b>\n\nУ вас пока нет избранных проектов.\nДобавляйте из каталога!"
        kb = back_keyboard("back_menu")
        if edit and hasattr(target, "message"):
            await target.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
        else:
            await target.answer(text, parse_mode="HTML", reply_markup=kb)
        return

    proj_repo = ProjectRepo(session)
    rows = []
    for fav in favs[:20]:
        project = await proj_repo.get(fav.project_id)
        if not project or not project.is_active:
            continue
        emoji = "📢" if project.type.value == "channel" else "🤖" if project.type.value == "bot" else "💬"
        verified = " ✅" if project.is_verified else ""
        rows.append([
            InlineKeyboardButton(
                text=f"{emoji} {project.title}{verified}",
                callback_data=f"fav_view_{project.project_id}",
            ),
            InlineKeyboardButton(
                text="🗑",
                callback_data=f"fav_remove_{project.project_id}",
            ),
        ])

    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])
    text = f"⭐ <b>Избранное</b> ({len(rows) - 1} проектов)"
    kb = InlineKeyboardMarkup(inline_keyboard=rows)

    if edit and hasattr(target, "message"):
        await target.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    else:
        await target.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("fav_toggle_"))
async def fav_toggle(callback: CallbackQuery, session: AsyncSession) -> None:
    """Toggle favorite by service_id (from catalog)."""
    if not callback.from_user:
        return
    service_id = int(callback.data.split("_")[-1])
    svc_repo = ServiceRepo(session)
    service = await svc_repo.get(service_id)
    if not service:
        await callback.answer("Услуга не найдена", show_alert=True)
        return
    project_id = service.project_id
    repo = FavoriteRepo(session)
    if await repo.is_favorited(callback.from_user.id, project_id):
        await repo.remove(callback.from_user.id, project_id)
        await callback.answer("Удалено из избранного")
    else:
        await repo.add(callback.from_user.id, project_id)
        await callback.answer("⭐ Добавлено в избранное!")


@router.callback_query(F.data.startswith("fav_add_"))
async def fav_add(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user:
        return
    project_id = int(callback.data.split("_")[-1])
    repo = FavoriteRepo(session)
    result = await repo.add(callback.from_user.id, project_id)
    if result:
        await callback.answer("⭐ Добавлено в избранное!")
    else:
        await callback.answer("Уже в избранном")


@router.callback_query(F.data.startswith("fav_remove_"))
async def fav_remove(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    project_id = int(callback.data.split("_")[-1])
    repo = FavoriteRepo(session)
    removed = await repo.remove(callback.from_user.id, project_id)
    if removed:
        await callback.answer("Удалено из избранного")
        await _show_favorites(callback, session, callback.from_user.id, edit=True)
    else:
        await callback.answer("Не найдено в избранном")


@router.callback_query(F.data.startswith("fav_view_"))
async def fav_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    project_id = int(callback.data.split("_")[-1])
    proj_repo = ProjectRepo(session)
    project = await proj_repo.get(project_id)

    if not project:
        await callback.answer("Проект не найден", show_alert=True)
        return

    from bot.utils.formatters import fmt_project_card
    card = fmt_project_card(
        title=project.title,
        username=project.username,
        project_type=project.type.value,
        subscribers=project.subscribers_count,
        avg_rating=project.avg_rating,
        total_deals=project.total_deals,
        is_verified=project.is_verified,
        is_boosted=project.is_boosted,
        is_pro=False,
        stats_updated_at=project.stats_updated_at,
        description=project.description,
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Услуги", callback_data=f"cat_project_{project_id}")],
        [InlineKeyboardButton(text="🗑 Убрать из избранного", callback_data=f"fav_remove_{project_id}")],
        [InlineKeyboardButton(text="◀️ К избранному", callback_data="menu_favorites")],
    ])

    await callback.message.edit_text(card, parse_mode="HTML", reply_markup=kb)
    await callback.answer()
