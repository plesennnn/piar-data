from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.ban import TargetType
from bot.db.repositories.ban_repo import BanRepo
from bot.fsm.appeal import AppealFSM
from bot.keyboards.inline import back_keyboard
from bot.utils.constants import VIOLATION_TYPES
from bot.utils.formatters import fmt_date
from bot.utils.chat_cleanup import fsm_reply, safe_delete
from bot.utils.validators import sanitize_text

router = Router(name="appeal")

_APPEAL_CANCEL = "appeal_cancel"


def _appeal_pick_keyboard(bans) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in bans[:20]:
        vcode = item.violation_type.value
        title = VIOLATION_TYPES.get(vcode, vcode)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"#{item.ban_id} · {title}",
                    callback_data=f"appeal_pick_{item.ban_id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data=_APPEAL_CANCEL)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _appeal_text_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=_APPEAL_CANCEL)]]
    )


async def _notify_admins_appeal(message: Message, appeal_id: int, ban_id: int, user_id: int) -> None:
    text = (
        "📨 <b>Новая апелляция</b>\n\n"
        f"Appeal: #{appeal_id}\n"
        f"Ban: #{ban_id}\n"
        f"User: <code>{user_id}</code>\n"
        "Откройте /admin_appeals для обработки."
    )
    for admin_id in settings.admin_id_list:
        try:
            await message.bot.send_message(admin_id, text, parse_mode="HTML")
        except Exception:
            continue


async def _create_appeal(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
    ban_id: int,
    text: str,
) -> None:
    if not message.from_user:
        return
    ban_repo = BanRepo(session)
    ban = await ban_repo.get_ban(ban_id)
    if not ban or ban.target_type != TargetType.USER or ban.target_id != message.from_user.id:
        await message.answer("Блокировка не найдена или недоступна для апелляции.")
        return
    if not ban.appeal_allowed:
        await message.answer("По этой блокировке апелляция недоступна.")
        return
    if await ban_repo.has_pending_appeal(ban_id=ban_id, user_id=message.from_user.id):
        await message.answer("По этой блокировке уже есть открытая апелляция.")
        return

    appeal = await ban_repo.create_appeal(
        ban_id=ban_id,
        user_id=message.from_user.id,
        appeal_text=sanitize_text(text, max_length=2000),
    )
    await state.clear()
    await _notify_admins_appeal(message, appeal.appeal_id, ban_id, message.from_user.id)
    await message.answer(
        "✅ Апелляция отправлена.\n\n"
        f"ID: <b>#{appeal.appeal_id}</b>\n"
        f"По блокировке: <b>#{ban_id}</b>",
        parse_mode="HTML",
        reply_markup=back_keyboard("back_menu"),
    )


@router.message(Command("appeal"))
async def cmd_appeal(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return
    text = (message.text or "").strip()
    parts = text.split(maxsplit=2)
    if len(parts) >= 3:
        try:
            ban_id = int(parts[1])
        except ValueError:
            await message.answer("ban_id должен быть числом.")
            return
        if len(parts[2].strip()) < 10:
            await message.answer("Текст апелляции слишком короткий (минимум 10 символов).")
            return
        await _create_appeal(
            message=message,
            session=session,
            state=state,
            ban_id=ban_id,
            text=parts[2],
        )
        return

    bans = await BanRepo(session).list_user_bans(
        user_id=message.from_user.id,
        target_type=TargetType.USER,
        only_appealable=True,
        limit=20,
    )
    if not bans:
        await message.answer("У вас нет блокировок, доступных для апелляции.")
        return
    await state.clear()
    if len(parts) == 2:
        try:
            selected_ban_id = int(parts[1])
        except ValueError:
            await message.answer("ban_id должен быть числом.")
            return
        if not any(item.ban_id == selected_ban_id for item in bans):
            await message.answer("Блокировка не найдена или апелляция для неё недоступна.")
            return
        await state.set_state(AppealFSM.waiting_text)
        await state.update_data(appeal_ban_id=selected_ban_id)
        await message.answer(
            f"Введите текст апелляции по блокировке #{selected_ban_id}:",
            reply_markup=_appeal_text_keyboard(),
        )
        return

    lines = []
    for item in bans[:20]:
        vcode = item.violation_type.value
        title = VIOLATION_TYPES.get(vcode, vcode)
        lines.append(f"#{item.ban_id} · {title} · {fmt_date(item.created_at)}")
    await state.set_state(AppealFSM.waiting_ban_pick)
    await message.answer(
        "Выберите блокировку для апелляции:\n\n" + "\n".join(lines),
        reply_markup=_appeal_pick_keyboard(bans),
    )


@router.callback_query(F.data == _APPEAL_CANCEL)
async def appeal_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await callback.message.edit_text("Подача апелляции отменена.", reply_markup=back_keyboard("back_menu"))
    await callback.answer()


@router.callback_query(AppealFSM.waiting_ban_pick, F.data.startswith("appeal_pick_"))
async def appeal_pick(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    try:
        ban_id = int(callback.data.replace("appeal_pick_", ""))
    except ValueError:
        await callback.answer("Некорректный ban_id", show_alert=True)
        return
    bans = await BanRepo(session).list_user_bans(
        user_id=callback.from_user.id,
        target_type=TargetType.USER,
        only_appealable=True,
        limit=50,
    )
    if not any(item.ban_id == ban_id for item in bans):
        await callback.answer("Блокировка недоступна для апелляции.", show_alert=True)
        return

    await state.set_state(AppealFSM.waiting_text)
    await state.update_data(appeal_ban_id=ban_id)
    await callback.message.edit_text(
        f"Введите текст апелляции по блокировке #{ban_id}:",
        reply_markup=_appeal_text_keyboard(),
    )
    await callback.answer()


@router.message(AppealFSM.waiting_text)
async def appeal_waiting_text(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.text:
        return
    if len(message.text.strip()) < 10:
        await fsm_reply(message, state, "Текст слишком короткий. Минимум 10 символов.")
        return
    data = await state.get_data()
    ban_id = data.get("appeal_ban_id")
    if not isinstance(ban_id, int):
        await state.clear()
        await message.answer("Состояние апелляции потеряно. Запустите /appeal снова.")
        return
    await safe_delete(message)
    await _create_appeal(
        message=message,
        session=session,
        state=state,
        ban_id=ban_id,
        text=message.text,
    )
