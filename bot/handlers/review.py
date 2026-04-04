from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.repositories.review_repo import ReviewRepo
from bot.fsm.review import ReviewFSM
from bot.keyboards.inline import back_keyboard
from bot.services.rating import RatingService
from bot.utils.chat_cleanup import fsm_reply, safe_delete
from bot.utils.validators import sanitize_text

router = Router(name="review")

_SKIP_COMMENT_CB = "review_skip_comment"
_CANCEL_REVIEW_CB = "review_cancel"


def _rating_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="⭐ 1", callback_data="review_rate_1"),
            InlineKeyboardButton(text="⭐ 2", callback_data="review_rate_2"),
            InlineKeyboardButton(text="⭐ 3", callback_data="review_rate_3"),
        ],
        [
            InlineKeyboardButton(text="⭐ 4", callback_data="review_rate_4"),
            InlineKeyboardButton(text="⭐ 5", callback_data="review_rate_5"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=_CANCEL_REVIEW_CB)],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _comment_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Пропустить комментарий", callback_data=_SKIP_COMMENT_CB)],
            [InlineKeyboardButton(text="❌ Отмена", callback_data=_CANCEL_REVIEW_CB)],
        ]
    )


def _review_list_keyboard(items: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for deal_id, title in items[:15]:
        rows.append(
            [InlineKeyboardButton(text=f"Сделка #{deal_id} · {title}", callback_data=f"review_start_{deal_id}")]
        )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _parse_rating(raw: str) -> int | None:
    try:
        rating = int(raw.strip())
    except ValueError:
        return None
    if 1 <= rating <= 5:
        return rating
    return None


async def _safe_edit(callback: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    if not callback.message:
        return
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


async def _start_review_flow(
    session: AsyncSession,
    state: FSMContext,
    buyer_id: int,
    deal_id: int,
) -> tuple[bool, str]:
    ctx = await ReviewRepo(session).get_review_context_for_buyer(deal_id=deal_id, buyer_id=buyer_id)
    if not ctx:
        return False, "Сделка недоступна для отзыва (возможно, уже оценена или не завершена)."
    _deal, project_id = ctx
    await state.set_state(ReviewFSM.waiting_rating)
    await state.update_data(review_deal_id=deal_id, review_project_id=project_id)
    return True, (
        f"Оцените сделку #{deal_id} по шкале 1-5.\n"
        "Это обновит рейтинг проекта продавца."
    )


async def _save_review(
    session: AsyncSession,
    reviewer_id: int,
    deal_id: int,
    target_project_id: int,
    rating: int,
    comment: str | None,
) -> tuple[bool, str]:
    reviews = ReviewRepo(session)
    try:
        await reviews.create(
            deal_id=deal_id,
            reviewer_id=reviewer_id,
            target_project_id=target_project_id,
            rating=rating,
            comment=comment,
        )
    except IntegrityError:
        return False, "Отзыв по этой сделке уже существует."

    avg_rating, total_deals = await RatingService(session).recalc_project(target_project_id)
    return True, (
        f"✅ Отзыв сохранён.\n\n"
        f"Сделка: #{deal_id}\n"
        f"Оценка: {rating}/5\n"
        f"Новый рейтинг проекта: {avg_rating}/5.00\n"
        f"Завершённых сделок проекта: {total_deals}"
    )


@router.message(Command("review"))
async def cmd_review(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return
    parts = (message.text or "").split(maxsplit=3)

    if len(parts) >= 3:
        try:
            deal_id = int(parts[1])
        except ValueError:
            await message.answer("deal_id должен быть числом.")
            return
        rating = _parse_rating(parts[2])
        if rating is None:
            await message.answer("Оценка должна быть числом от 1 до 5.")
            return
        comment = sanitize_text(parts[3], max_length=1000) if len(parts) >= 4 else None
        ctx = await ReviewRepo(session).get_review_context_for_buyer(
            deal_id=deal_id,
            buyer_id=message.from_user.id,
        )
        if not ctx:
            await message.answer("Сделка недоступна для отзыва.")
            return
        _deal, project_id = ctx
        ok, text = await _save_review(
            session=session,
            reviewer_id=message.from_user.id,
            deal_id=deal_id,
            target_project_id=project_id,
            rating=rating,
            comment=comment,
        )
        await state.clear()
        await message.answer(text, reply_markup=back_keyboard("menu_deals"))
        return

    if len(parts) == 2:
        try:
            deal_id = int(parts[1])
        except ValueError:
            await message.answer("deal_id должен быть числом.")
            return
        ok, text = await _start_review_flow(
            session=session,
            state=state,
            buyer_id=message.from_user.id,
            deal_id=deal_id,
        )
        if not ok:
            await message.answer(text)
            return
        await message.answer(text, reply_markup=_rating_keyboard())
        return

    pending = await ReviewRepo(session).list_pending_deals_for_review(
        buyer_id=message.from_user.id,
        limit=20,
    )
    if not pending:
        await message.answer("У вас нет завершённых сделок, ожидающих отзыв.")
        return

    rows = [(deal.deal_id, title) for deal, _project_id, title in pending]
    await message.answer(
        "Выберите сделку для отзыва:",
        reply_markup=_review_list_keyboard(rows),
    )


@router.callback_query(F.data.regexp(r"^review_start_\d+$"))
async def review_start_callback(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user or not callback.data:
        return
    deal_id = int(callback.data.replace("review_start_", ""))
    ok, text = await _start_review_flow(
        session=session,
        state=state,
        buyer_id=callback.from_user.id,
        deal_id=deal_id,
    )
    if not ok:
        await callback.answer(text, show_alert=True)
        return
    await _safe_edit(callback, text, _rating_keyboard())
    await callback.answer()


@router.callback_query(F.data == _CANCEL_REVIEW_CB)
async def review_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await _safe_edit(callback, "Оставление отзыва отменено.", back_keyboard("menu_deals"))
    await callback.answer()


@router.callback_query(ReviewFSM.waiting_rating, F.data.regexp(r"^review_rate_[1-5]$"))
async def review_rating_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data:
        return
    rating = _parse_rating(callback.data.replace("review_rate_", ""))
    if rating is None:
        await callback.answer("Некорректная оценка.", show_alert=True)
        return
    await state.update_data(review_rating=rating)
    await state.set_state(ReviewFSM.waiting_comment)
    await _safe_edit(
        callback,
        f"Оценка: {rating}/5\n\n"
        "Напишите короткий комментарий (до 1000 символов) или пропустите.",
        _comment_keyboard(),
    )
    await callback.answer()


@router.message(ReviewFSM.waiting_rating)
async def review_rating_message(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    rating = _parse_rating(message.text)
    if rating is None:
        await fsm_reply(message, state, "Введите оценку числом от 1 до 5.")
        return
    await state.update_data(review_rating=rating)
    await state.set_state(ReviewFSM.waiting_comment)
    await safe_delete(message)
    await message.answer(
        f"Оценка: {rating}/5\n\n"
        "Напишите комментарий к отзыву или отправьте skip.",
        reply_markup=_comment_keyboard(),
    )


@router.callback_query(ReviewFSM.waiting_comment, F.data == _SKIP_COMMENT_CB)
async def review_skip_comment(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user:
        return
    data = await state.get_data()
    deal_id = int(data["review_deal_id"])
    project_id = int(data["review_project_id"])
    rating = int(data["review_rating"])
    ok, text = await _save_review(
        session=session,
        reviewer_id=callback.from_user.id,
        deal_id=deal_id,
        target_project_id=project_id,
        rating=rating,
        comment=None,
    )
    await state.clear()
    await _safe_edit(callback, text, back_keyboard("menu_deals"))
    await callback.answer("Отзыв сохранён" if ok else "Ошибка")


@router.message(ReviewFSM.waiting_comment)
async def review_comment_message(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user or not message.text:
        return
    text = message.text.strip()
    comment: str | None
    if text.lower() in {"skip", "пропустить", "-"}:
        comment = None
    else:
        comment = sanitize_text(text, max_length=1000)

    data = await state.get_data()
    deal_id = int(data["review_deal_id"])
    project_id = int(data["review_project_id"])
    rating = int(data["review_rating"])
    ok, result_text = await _save_review(
        session=session,
        reviewer_id=message.from_user.id,
        deal_id=deal_id,
        target_project_id=project_id,
        rating=rating,
        comment=comment,
    )
    await state.clear()
    await safe_delete(message)
    await message.answer(result_text, reply_markup=back_keyboard("menu_deals"))
