from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.ban import ReportStatus
from bot.db.repositories.ban_repo import BanRepo
from bot.db.repositories.user_repo import UserRepo
from bot.keyboards.admin import admin_section_back_keyboard
from bot.utils.formatters import fmt_date

from .common import require_admin_callback, require_admin_message

router = Router(name="admin_appeals")


def _appeals_keyboard(appeal_ids: list[int]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for appeal_id in appeal_ids[:20]:
        rows.append(
            [InlineKeyboardButton(text=f"Апелляция #{appeal_id}", callback_data=f"admin_appeal_view_{appeal_id}")]
        )
    rows.append([InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_panel_appeals")])
    rows.append([InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_refresh")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _appeal_resolve_keyboard(appeal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Удовлетворить",
                    callback_data=f"admin_appeal_resolve_{appeal_id}_approve",
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=f"admin_appeal_resolve_{appeal_id}_reject",
                ),
            ],
            [InlineKeyboardButton(text="◀️ К списку", callback_data="admin_panel_appeals")],
        ]
    )


@router.message(Command("admin_appeals"))
async def cmd_admin_appeals(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    appeals = await BanRepo(session).list_appeals(status=ReportStatus.PENDING, limit=50)
    if not appeals:
        await message.answer(
            "📨 <b>Апелляции</b>\n\nОткрытых апелляций нет.",
            parse_mode="HTML",
            reply_markup=admin_section_back_keyboard(),
        )
        return

    lines = [
        f"#{item.appeal_id} · user:{item.user_id} · ban:{item.ban_id} · {fmt_date(item.created_at)}"
        for item in appeals[:20]
    ]
    await message.answer(
        "📨 <b>Открытые апелляции</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=_appeals_keyboard([item.appeal_id for item in appeals]),
    )


@router.callback_query(F.data == "admin_panel_appeals")
async def admin_appeals_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message:
        return
    if not await require_admin_callback(callback):
        return

    appeals = await BanRepo(session).list_appeals(status=ReportStatus.PENDING, limit=50)
    if not appeals:
        await callback.message.edit_text(
            "📨 <b>Апелляции</b>\n\nОткрытых апелляций нет.",
            parse_mode="HTML",
            reply_markup=admin_section_back_keyboard(),
        )
        await callback.answer()
        return

    lines = [
        f"#{item.appeal_id} · user:{item.user_id} · ban:{item.ban_id} · {fmt_date(item.created_at)}"
        for item in appeals[:20]
    ]
    await callback.message.edit_text(
        "📨 <b>Открытые апелляции</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=_appeals_keyboard([item.appeal_id for item in appeals]),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_appeal_view_\d+$"))
async def admin_appeal_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message or not callback.data:
        return
    if not await require_admin_callback(callback):
        return
    appeal_id = int(callback.data.replace("admin_appeal_view_", ""))
    appeal = await BanRepo(session).get_appeal(appeal_id)
    if not appeal:
        await callback.answer("Апелляция не найдена.", show_alert=True)
        return

    text = (
        f"📨 <b>Апелляция #{appeal.appeal_id}</b>\n\n"
        f"Статус: <b>{appeal.status.value}</b>\n"
        f"User: <code>{appeal.user_id}</code>\n"
        f"Ban: <code>{appeal.ban_id}</code>\n"
        f"Дата: {fmt_date(appeal.created_at)}\n\n"
        f"Текст:\n{appeal.appeal_text}\n\n"
        f"Ответ: {appeal.admin_response or '—'}"
    )
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=_appeal_resolve_keyboard(appeal.appeal_id),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_appeal_resolve_\d+_(approve|reject)$"))
async def admin_appeal_resolve(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message or not callback.data:
        return
    if not await require_admin_callback(callback):
        return

    payload = callback.data.replace("admin_appeal_resolve_", "")
    appeal_raw, action = payload.rsplit("_", 1)
    appeal_id = int(appeal_raw)
    appeal = await BanRepo(session).get_appeal(appeal_id)
    if not appeal:
        await callback.answer("Апелляция не найдена.", show_alert=True)
        return

    if action == "approve":
        await BanRepo(session).set_appeal_status(
            appeal_id=appeal_id,
            status=ReportStatus.CONFIRMED,
            admin_response="Апелляция удовлетворена",
        )
        await UserRepo(session).unban_user(appeal.user_id)
        text = f"✅ Апелляция #{appeal_id} удовлетворена. Пользователь разбанен."
    else:
        await BanRepo(session).set_appeal_status(
            appeal_id=appeal_id,
            status=ReportStatus.REJECTED,
            admin_response="Апелляция отклонена",
        )
        text = f"❌ Апелляция #{appeal_id} отклонена."

    await callback.message.edit_text(text, reply_markup=admin_section_back_keyboard())
    await callback.answer("Сохранено")


@router.message(Command("admin_appeal"))
async def cmd_admin_appeal(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    if not message.text:
        await message.answer("Формат: /admin_appeal appeal_id approve|reject [ответ]")
        return
    parts = message.text.split(maxsplit=3)
    if len(parts) < 3:
        await message.answer("Формат: /admin_appeal appeal_id approve|reject [ответ]")
        return
    try:
        appeal_id = int(parts[1])
    except ValueError:
        await message.answer("appeal_id должен быть числом.")
        return
    action = parts[2].strip().lower()
    response = parts[3].strip() if len(parts) > 3 else None
    if action not in {"approve", "reject"}:
        await message.answer("Действие должно быть approve или reject.")
        return

    appeal = await BanRepo(session).get_appeal(appeal_id)
    if not appeal:
        await message.answer("Апелляция не найдена.")
        return

    if action == "approve":
        await BanRepo(session).set_appeal_status(
            appeal_id=appeal_id,
            status=ReportStatus.CONFIRMED,
            admin_response=response or "Апелляция удовлетворена",
        )
        await UserRepo(session).unban_user(appeal.user_id)
        await message.answer(f"✅ Апелляция #{appeal_id} удовлетворена. Пользователь разбанен.")
        return

    await BanRepo(session).set_appeal_status(
        appeal_id=appeal_id,
        status=ReportStatus.REJECTED,
        admin_response=response or "Апелляция отклонена",
    )
    await message.answer(f"❌ Апелляция #{appeal_id} отклонена.")
