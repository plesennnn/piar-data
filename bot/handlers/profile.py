import logging
from datetime import datetime, timezone

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.repositories.project_repo import ProjectRepo
from bot.db.repositories.user_repo import UserRepo
from bot.keyboards.inline import back_keyboard
from bot.utils.formatters import fmt_coin, fmt_date, fmt_profile

logger = logging.getLogger(__name__)
router = Router(name="profile")


def _profile_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="📋 Мои проекты", callback_data="menu_projects"),
            InlineKeyboardButton(text="🤝 Мои сделки", callback_data="menu_deals"),
        ],
        [
            InlineKeyboardButton(text="💰 Кошелёк", callback_data="menu_wallet"),
            InlineKeyboardButton(text="💎 PRO подписка", callback_data="profile_pro"),
        ],
        [
            InlineKeyboardButton(
                text="🔗 Реферальная ссылка",
                callback_data="profile_referral",
            ),
        ],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _build_profile_text(session: AsyncSession, user_id: int, username: str | None) -> str:
    repo = UserRepo(session)
    user = await repo.get(user_id)
    if not user:
        return "Пользователь не найден."

    proj_repo = ProjectRepo(session)
    projects = await proj_repo.list_by_owner(user_id)
    verified_count = sum(1 for p in projects if p.is_verified)

    pro_text = ""
    if user.is_pro and user.pro_until:
        now = datetime.now(timezone.utc)
        if user.pro_until > now:
            days_left = (user.pro_until - now).days
            pro_text = f"\n💎 PRO до {fmt_date(user.pro_until)} ({days_left} дн.)"
        else:
            pro_text = "\n💎 PRO истекла"

    text = fmt_profile(
        username=user.username or username,
        balance=user.balance,
        frozen_balance=user.frozen_balance,
        is_pro=user.is_pro,
        is_verified=user.is_verified,
        completed_deals=user.completed_deals,
        created_at=user.created_at,
    )

    text += pro_text
    text += f"\n📋 Проектов: {len(projects)} (верифицировано: {verified_count})"
    text += f"\n⚠️ Споров: {user.dispute_count}"

    if user.referrer_id:
        text += f"\n👥 Приглашён: ID {user.referrer_id}"

    return text


@router.message(Command("profile"))
async def cmd_profile(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    text = await _build_profile_text(session, message.from_user.id, message.from_user.username)
    await message.answer(text, parse_mode="HTML", reply_markup=_profile_keyboard(message.from_user.id))


@router.callback_query(F.data == "menu_profile")
async def menu_profile(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    text = await _build_profile_text(session, callback.from_user.id, callback.from_user.username)
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=_profile_keyboard(callback.from_user.id),
    )
    await callback.answer()


@router.callback_query(F.data == "profile_referral")
async def profile_referral(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message:
        return
    bot_info = await callback.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{callback.from_user.id}"
    await callback.message.edit_text(
        "🔗 <b>Реферальная программа</b>\n\n"
        "Приглашайте пользователей и получайте 1% от комиссий их сделок в ADcoin.\n\n"
        f"Ваша ссылка:\n<code>{ref_link}</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ К профилю", callback_data="menu_profile")],
        ]),
    )
    await callback.answer()


@router.callback_query(F.data == "profile_pro")
async def profile_pro(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return

    user = await UserRepo(session).get(callback.from_user.id)
    if not user:
        await callback.answer("Ошибка", show_alert=True)
        return

    now = datetime.now(timezone.utc)
    if user.is_pro and user.pro_until and user.pro_until > now:
        days_left = (user.pro_until - now).days
        status = f"✅ Активна до {fmt_date(user.pro_until)} ({days_left} дн.)"
    else:
        status = "❌ Не активна"

    text = (
        "💎 <b>PRO подписка</b>\n\n"
        f"Статус: {status}\n\n"
        "<b>Преимущества:</b>\n"
        "• Комиссия сделок 4% вместо 8%\n"
        "• Верифицированный+PRO — 3%\n"
        "• Приоритет в каталоге\n"
        "• Значок 💎 в профиле\n\n"
        "<b>Тарифы:</b>\n"
        f"1 месяц — {fmt_coin(settings.pro_price_1m)}\n"
        f"3 месяца — {fmt_coin(settings.pro_price_3m)}\n"
        f"12 месяцев — {fmt_coin(settings.pro_price_12m)}"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="1 мес", callback_data="buy_pro_1m"),
            InlineKeyboardButton(text="3 мес", callback_data="buy_pro_3m"),
            InlineKeyboardButton(text="12 мес", callback_data="buy_pro_12m"),
        ],
        [InlineKeyboardButton(text="◀️ К профилю", callback_data="menu_profile")],
    ])

    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("buy_pro_"))
async def buy_pro(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    period = callback.data.replace("buy_pro_", "")
    from bot.utils.constants import PRO_DURATIONS

    prices = {
        "1m": settings.pro_price_1m,
        "3m": settings.pro_price_3m,
        "12m": settings.pro_price_12m,
    }
    days = PRO_DURATIONS.get(period)
    price = prices.get(period)
    if not days or not price:
        await callback.answer("Неизвестный период", show_alert=True)
        return

    repo = UserRepo(session)
    user = await repo.get(callback.from_user.id)
    if not user:
        await callback.answer("Ошибка", show_alert=True)
        return

    if user.balance < price:
        await callback.answer(
            f"Недостаточно средств. Нужно {fmt_coin(price)}, у вас {fmt_coin(user.balance)}",
            show_alert=True,
        )
        return

    from datetime import timedelta
    from bot.db.repositories.wallet_repo import WalletRepo
    from bot.db.models.wallet import TransactionType

    now = datetime.now(timezone.utc)
    # Если PRO уже активна — продлеваем
    if user.is_pro and user.pro_until and user.pro_until > now:
        new_until = user.pro_until + timedelta(days=days)
    else:
        new_until = now + timedelta(days=days)

    user.balance -= price
    balance_after = user.balance

    wallet = WalletRepo(session)
    await wallet.create_tx(
        user_id=callback.from_user.id,
        tx_type=TransactionType.PRO_PAYMENT,
        amount=-price,
        balance_before=balance_after + price,
        balance_after=balance_after,
        note=f"PRO подписка {period}",
    )

    await repo.set_pro(callback.from_user.id, until=new_until)

    await callback.message.edit_text(
        f"✅ PRO подписка активирована!\n\n"
        f"Списано: {fmt_coin(price)}\n"
        f"Активна до: {fmt_date(new_until)}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ К профилю", callback_data="menu_profile")],
        ]),
    )
    await callback.answer("PRO активирована!")
    logger.info("User %d bought PRO %s until %s", callback.from_user.id, period, new_until)
