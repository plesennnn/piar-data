import logging

from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.repositories.user_repo import UserRepo
from bot.fsm.onboarding import OnboardingFSM
from bot.keyboards.inline import tos_keyboard
from bot.keyboards.main_menu import main_menu_keyboard
from bot.services.checks import activate_check_by_code, extract_check_code
from bot.services.notifications import NotificationService
from bot.utils.formatters import fmt_coin

logger = logging.getLogger(__name__)
router = Router(name="start")


@router.message(CommandStart())
async def cmd_start(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    username = message.from_user.username

    # Парсим deep-link: /start check_ABCD1234 или /start ref_12345
    args = message.text.split(maxsplit=1)
    deep_link = args[1] if len(args) > 1 else ""

    referrer_id: int | None = None
    if deep_link.startswith("ref_"):
        try:
            referrer_id = int(deep_link[4:])
            if referrer_id == user_id:
                referrer_id = None
        except ValueError:
            referrer_id = None

    repo = UserRepo(session)
    user, created = await repo.get_or_create(
        user_id=user_id,
        username=username,
        referrer_id=referrer_id,
    )

    if created:
        logger.info("New user registered: %d (@%s), referrer=%s", user_id, username, referrer_id)

    # Deep-link на чек
    if deep_link.startswith("check_"):
        if user.tos_accepted_at is None:
            await message.answer(
                "👋 Добро пожаловать в <b>Piar Data</b>!\n\n"
                "Для начала работы необходимо принять правила сервиса.",
                parse_mode="HTML",
                reply_markup=tos_keyboard(),
            )
            await state.set_state(OnboardingFSM.waiting_tos_accept)
            await state.update_data(pending_check=deep_link[6:])
            return
        check_code = extract_check_code(deep_link)
        if not check_code:
            await message.answer("Некорректный код чека.")
            return
        try:
            activation = await activate_check_by_code(
                session=session,
                user_id=user_id,
                username=username,
                code=check_code,
            )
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
            await message.answer(
                "✅ Чек активирован!\n\n"
                f"Чек #{activation.check_id}\n"
                f"Зачислено: {fmt_coin(activation.amount)}",
            )
        except ValueError as exc:
            await message.answer(str(exc))
        await state.clear()
        return

    # Если правила уже приняты — показываем меню
    if user.tos_accepted_at is not None:
        await message.answer(
            f"👋 С возвращением, <b>@{username or 'пользователь'}</b>!\n\n"
            f"Используйте меню для навигации.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(is_admin=user_id in settings.admin_id_list),
        )
        await state.clear()
        return

    # Онбординг — показываем правила
    await message.answer(
        "👋 Добро пожаловать в <b>AD Marketplace</b>!\n\n"
        "Это маркетплейс рекламы и взаимного пиара для Telegram-каналов, ботов и чатов.\n\n"
        "Для начала работы примите правила сервиса:",
        parse_mode="HTML",
        reply_markup=tos_keyboard(),
    )
    await state.set_state(OnboardingFSM.waiting_tos_accept)


@router.callback_query(F.data == "tos_accept")
async def on_tos_accept(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user or not callback.message:
        return

    user_id = callback.from_user.id
    repo = UserRepo(session)
    await repo.accept_tos(user_id)

    await callback.message.edit_text(
        "✅ Правила приняты! Добро пожаловать в <b>AD Marketplace</b>!\n\n"
        "Используйте меню для навигации.",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(is_admin=user_id in settings.admin_id_list),
    )
    await callback.answer("Правила приняты!")

    # Проверяем отложенный чек
    data = await state.get_data()
    pending_check = data.get("pending_check")
    await state.clear()

    if pending_check:
        check_code = extract_check_code(f"check_{pending_check}")
        if not check_code:
            await callback.message.answer("Не удалось распознать отложенный чек.")
            return
        try:
            activation = await activate_check_by_code(
                session=session,
                user_id=user_id,
                username=callback.from_user.username,
                code=check_code,
            )
            notifier = NotificationService(callback.bot)
            await notifier.notify_check_activated_progress(
                creator_id=activation.creator_id,
                check_code=activation.check_code,
                activator_id=activation.activator_id,
                activator_username=activation.activator_username,
                amount=activation.amount,
                used_activations=activation.used_activations,
                max_activations=activation.max_activations,
            )
            await callback.message.answer(
                "✅ Отложенный чек активирован!\n\n"
                f"Чек #{activation.check_id}\n"
                f"Зачислено: {fmt_coin(activation.amount)}",
            )
        except ValueError as exc:
            await callback.message.answer(f"🎫 Отложенный чек не активирован: {exc}")

    logger.info("User %d accepted TOS", user_id)
