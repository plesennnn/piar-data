import logging

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.project import ProjectType
from bot.db.repositories.project_repo import ProjectRepo
from bot.db.repositories.service_repo import ServiceRepo
from bot.fsm.project import AddProjectFSM, EditProjectFSM, VerifyProjectFSM
from bot.keyboards.inline import back_keyboard, confirm_cancel_keyboard
from bot.services.verification import VerificationService
from bot.utils.formatters import fmt_coin, fmt_date, fmt_project_card
from bot.utils.chat_cleanup import fsm_reply, safe_delete
from bot.utils.validators import (
    normalize_username,
    sanitize_text,
    validate_positive_int,
    validate_tg_link,
    validate_tg_username,
)

logger = logging.getLogger(__name__)
router = Router(name="project")

PROJECT_TYPE_KB = InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(text="📢 Канал", callback_data="ptype_channel"),
        InlineKeyboardButton(text="🤖 Бот", callback_data="ptype_bot"),
        InlineKeyboardButton(text="💬 Чат", callback_data="ptype_chat"),
    ],
    [InlineKeyboardButton(text="❌ Отмена", callback_data="ptype_cancel")],
])


def _verify_project_list_keyboard(projects) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for project in projects:
        status = "✅" if project.is_verified else "🆕"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{status} @{project.username} · {project.title}",
                    callback_data=f"verify_pick_{project.project_id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="menu_projects")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _verify_process_keyboard(project_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🤖 Проверить права бота", callback_data=f"verify_admin_{project_id}")],
            [InlineKeyboardButton(text="🔄 Новый код", callback_data=f"verify_pick_{project_id}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="verify_cancel")],
        ]
    )


def _extract_forwarded_chat_username(message: Message) -> str | None:
    forward_chat = getattr(message, "forward_from_chat", None)
    if forward_chat and getattr(forward_chat, "username", None):
        return str(forward_chat.username)

    forward_origin = getattr(message, "forward_origin", None)
    origin_chat = getattr(forward_origin, "chat", None)
    if origin_chat and getattr(origin_chat, "username", None):
        return str(origin_chat.username)
    return None


# ────────── /addproject ──────────

@router.message(Command("addproject"))
async def cmd_add_project(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return
    repo = ProjectRepo(session)
    if not await repo.can_create(message.from_user.id):
        await message.answer("⚠️ Достигнут лимит проектов.")
        return
    await message.answer("Выберите тип проекта:", reply_markup=PROJECT_TYPE_KB)
    await state.set_state(AddProjectFSM.waiting_type)


@router.callback_query(AddProjectFSM.waiting_type, F.data.startswith("ptype_"))
async def on_project_type(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    choice = callback.data.split("_", 1)[1]
    if choice == "cancel":
        await callback.message.edit_text("Отменено.")
        await state.clear()
        await callback.answer()
        return

    type_map = {"channel": ProjectType.CHANNEL, "bot": ProjectType.BOT, "chat": ProjectType.CHAT}
    project_type = type_map.get(choice)
    if not project_type:
        await callback.answer("Неизвестный тип")
        return

    await state.update_data(project_type=project_type.value)
    await callback.message.edit_text(
        "Введите @username проекта (без @):"
    )
    await state.set_state(AddProjectFSM.waiting_username)
    await callback.answer()


@router.message(AddProjectFSM.waiting_username)
async def on_project_username(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите username текстом.")
        return

    username = normalize_username(message.text)
    if not validate_tg_username(username):
        await fsm_reply(message, state, "⚠️ Некорректный username. Попробуйте ещё раз:")
        return

    repo = ProjectRepo(session)
    existing = await repo.get_by_username(username)
    if existing:
        await fsm_reply(message, state, "⚠️ Проект с таким username уже зарегистрирован. Введите другой:")
        return

    await state.update_data(username=username)
    await fsm_reply(message, state, "Введите название проекта:")
    await state.set_state(AddProjectFSM.waiting_title)


@router.message(AddProjectFSM.waiting_title)
async def on_project_title(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите название текстом.")
        return
    title = sanitize_text(message.text, max_length=255)
    await state.update_data(title=title)
    await fsm_reply(message, state, "Введите описание проекта (до 1000 символов):")
    await state.set_state(AddProjectFSM.waiting_description)


@router.message(AddProjectFSM.waiting_description)
async def on_project_description(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите описание текстом.")
        return
    description = sanitize_text(message.text, max_length=1000)
    await state.update_data(description=description)
    await fsm_reply(message, state, "Введите количество подписчиков (число):")
    await state.set_state(AddProjectFSM.waiting_subscribers)


@router.message(AddProjectFSM.waiting_subscribers)
async def on_project_subscribers(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите число.")
        return
    count = validate_positive_int(message.text)
    if count is None:
        await fsm_reply(message, state, "⚠️ Введите корректное положительное число:")
        return
    await state.update_data(subscribers_count=count)

    data = await state.get_data()
    type_labels = {"channel": "📢 Канал", "bot": "🤖 Бот", "chat": "💬 Чат"}
    summary = (
        f"<b>Новый проект:</b>\n\n"
        f"Тип: {type_labels.get(data['project_type'], data['project_type'])}\n"
        f"Username: @{data['username']}\n"
        f"Название: {data['title']}\n"
        f"Подписчиков: {count:,}\n\n"
        f"Описание:\n{data['description']}"
    )
    await fsm_reply(message, state, summary, parse_mode="HTML", reply_markup=confirm_cancel_keyboard("addproj"))
    await state.set_state(AddProjectFSM.confirm)


@router.callback_query(AddProjectFSM.confirm, F.data == "addproj_confirm")
async def on_project_confirm(
    callback: CallbackQuery, session: AsyncSession, state: FSMContext
) -> None:
    if not callback.from_user or not callback.message:
        return

    data = await state.get_data()
    user_id = callback.from_user.id
    repo = ProjectRepo(session)

    project = await repo.create(
        owner_id=user_id,
        registrar_id=user_id,
        title=data["title"],
        username=data["username"],
        project_type=ProjectType(data["project_type"]),
        description=data["description"],
        subscribers_count=data["subscribers_count"],
    )

    await callback.message.edit_text(
        f"✅ Проект <b>{project.title}</b> (@{project.username}) создан!\n"
        f"ID: {project.project_id}\n\n"
        f"Для верификации владения используйте /verify",
        parse_mode="HTML",
    )
    await state.clear()
    await callback.answer("Проект создан!")
    logger.info("User %d created project %d (@%s)", user_id, project.project_id, project.username)


@router.callback_query(AddProjectFSM.confirm, F.data == "addproj_cancel")
async def on_project_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await callback.message.edit_text("❌ Создание проекта отменено.")
    await state.clear()
    await callback.answer()


# ────────── /verify ──────────

@router.message(Command("verify"))
async def cmd_verify_project(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return
    await state.clear()
    projects = await ProjectRepo(session).list_by_owner(message.from_user.id)
    if not projects:
        await message.answer("У вас нет проектов для верификации. Сначала создайте проект через /addproject.")
        return
    await message.answer(
        "Выберите проект для верификации владения:",
        reply_markup=_verify_project_list_keyboard(projects),
    )


@router.callback_query(F.data == "verify_cancel")
async def verify_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await callback.message.edit_text(
        "Верификация отменена.",
        reply_markup=back_keyboard("menu_projects"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("verify_pick_"))
async def verify_pick_project(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    try:
        project_id = int(callback.data.split("_")[-1])
    except ValueError:
        await callback.answer("Некорректный проект", show_alert=True)
        return

    repo = ProjectRepo(session)
    project = await repo.get(project_id)
    if not project or not project.is_active:
        await callback.answer("Проект не найден", show_alert=True)
        return
    if project.owner_id != callback.from_user.id:
        await callback.answer("Можно верифицировать только свои проекты", show_alert=True)
        return
    if project.is_verified:
        await callback.answer("Проект уже верифицирован", show_alert=True)
        return

    verifier = VerificationService()
    challenge = await verifier.start_challenge(
        user_id=callback.from_user.id,
        project_id=project.project_id,
        project_username=project.username,
        project_type=project.type.value,
    )
    await state.set_state(VerifyProjectFSM.waiting_proof)
    await state.update_data(verify_project_id=project.project_id)

    if project.type == ProjectType.BOT:
        instructions = (
            "1) Добавьте код в bio/description бота через BotFather\n"
            "2) Нажмите «Проверить права бота»"
        )
    else:
        instructions = (
            "1) Опубликуйте этот код в вашем проекте\n"
            "2) Перешлите сообщение с кодом в бота или отправьте ссылку на сообщение\n\n"
            "Для приватного проекта можно дать боту права администратора и нажать кнопку проверки."
        )

    await callback.message.edit_text(
        "✅ <b>Челлендж верификации создан</b>\n\n"
        f"Проект: <b>{project.title}</b> (@{project.username})\n"
        f"Код: <code>{challenge.phrase}</code>\n"
        f"Действует до: {fmt_date(challenge.expires_at)}\n\n"
        f"{instructions}",
        parse_mode="HTML",
        reply_markup=_verify_process_keyboard(project.project_id),
    )
    await callback.answer()


@router.message(VerifyProjectFSM.waiting_proof)
async def verify_by_forwarded_message(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not message.from_user:
        return
    data = await state.get_data()
    project_id = data.get("verify_project_id")
    if not isinstance(project_id, int):
        await state.clear()
        await safe_delete(message)
        await message.answer("Состояние верификации утеряно. Запустите /verify снова.")
        return

    project = await ProjectRepo(session).get(project_id)
    if not project or project.owner_id != message.from_user.id:
        await state.clear()
        await safe_delete(message)
        await message.answer("Проект не найден или недоступен.")
        return

    verifier = VerificationService()
    result = await verifier.validate_forwarded_proof(
        user_id=message.from_user.id,
        project_id=project_id,
        forwarded_chat_username=_extract_forwarded_chat_username(message),
        text=message.text or message.caption,
    )
    if not result.ok:
        await safe_delete(message)
        await message.answer(result.message)
        return

    await safe_delete(message)
    await ProjectRepo(session).verify(project_id)
    await verifier.clear_challenge(user_id=message.from_user.id, project_id=project_id)
    await state.clear()
    await message.answer(
        f"✅ Проект <b>{project.title}</b> (@{project.username}) успешно верифицирован.",
        parse_mode="HTML",
        reply_markup=back_keyboard("menu_projects"),
    )


@router.callback_query(F.data.startswith("verify_admin_"))
async def verify_by_bot_admin(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    try:
        project_id = int(callback.data.split("_")[-1])
    except ValueError:
        await callback.answer("Некорректный проект", show_alert=True)
        return

    project = await ProjectRepo(session).get(project_id)
    if not project or project.owner_id != callback.from_user.id:
        await callback.answer("Проект не найден", show_alert=True)
        return
    if project.is_verified:
        await callback.answer("Проект уже верифицирован", show_alert=True)
        return

    verifier = VerificationService()
    result = await verifier.validate_bot_admin(
        bot=callback.bot,
        user_id=callback.from_user.id,
        project_id=project_id,
        project_username=project.username,
    )
    if not result.ok:
        await callback.answer(result.message, show_alert=True)
        return

    await ProjectRepo(session).verify(project_id)
    await verifier.clear_challenge(user_id=callback.from_user.id, project_id=project_id)
    await state.clear()
    await callback.message.edit_text(
        f"✅ Проект <b>{project.title}</b> (@{project.username}) верифицирован по правам бота.",
        parse_mode="HTML",
        reply_markup=back_keyboard("menu_projects"),
    )
    await callback.answer("Верификация завершена")


# ────────── /myprojects ──────────

@router.message(Command("myprojects"))
async def cmd_my_projects(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    repo = ProjectRepo(session)
    projects = await repo.list_by_user(message.from_user.id)

    if not projects:
        await message.answer(
            "У вас пока нет проектов.\nИспользуйте /addproject чтобы добавить.",
        )
        return

    for p in projects:
        card = fmt_project_card(
            title=p.title,
            username=p.username,
            project_type=p.type.value,
            subscribers=p.subscribers_count,
            avg_rating=p.avg_rating,
            total_deals=p.total_deals,
            is_verified=p.is_verified,
            is_boosted=p.is_boosted,
            is_pro=False,
            stats_updated_at=p.stats_updated_at,
            description=p.description,
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ Редактировать", callback_data=f"editproj_{p.project_id}"
                ),
                InlineKeyboardButton(
                    text="📋 Услуги", callback_data=f"projservices_{p.project_id}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🗑 Удалить", callback_data=f"delproj_{p.project_id}"
                ),
            ],
        ])
        await message.answer(card, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "menu_projects")
async def menu_projects(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    repo = ProjectRepo(session)
    projects = await repo.list_by_user(callback.from_user.id)

    if not projects:
        await callback.message.edit_text(
            "У вас пока нет проектов.\nИспользуйте /addproject чтобы добавить.",
            reply_markup=back_keyboard(),
        )
        await callback.answer()
        return

    text_parts = []
    buttons = []
    for p in projects:
        emoji = "📢" if p.type.value == "channel" else "🤖" if p.type.value == "bot" else "💬"
        verified = " ✅" if p.is_verified else ""
        text_parts.append(f"{emoji} <b>{p.title}</b> @{p.username}{verified} — {p.subscribers_count:,} подп.")
        buttons.append([
            InlineKeyboardButton(
                text=f"{emoji} {p.title}", callback_data=f"viewproj_{p.project_id}"
            )
        ])

    buttons.append([InlineKeyboardButton(text="➕ Добавить проект", callback_data="add_project_start")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])

    await callback.message.edit_text(
        "📋 <b>Мои проекты</b>\n\n" + "\n".join(text_parts),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.callback_query(F.data == "add_project_start")
async def add_project_inline(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    if not callback.from_user or not callback.message:
        return
    repo = ProjectRepo(session)
    if not await repo.can_create(callback.from_user.id):
        await callback.answer("Достигнут лимит проектов.", show_alert=True)
        return
    await callback.message.edit_text("Выберите тип проекта:", reply_markup=PROJECT_TYPE_KB)
    await state.set_state(AddProjectFSM.waiting_type)
    await callback.answer()


# ────────── Просмотр проекта ──────────

@router.callback_query(F.data.startswith("viewproj_"))
async def view_project(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message:
        return
    project_id = int(callback.data.split("_")[1])
    repo = ProjectRepo(session)
    project = await repo.get(project_id)

    if not project:
        await callback.answer("Проект не найден", show_alert=True)
        return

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
        [
            InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"editproj_{project_id}"),
            InlineKeyboardButton(text="📋 Услуги", callback_data=f"projservices_{project_id}"),
        ],
        [
            InlineKeyboardButton(text="👥 Команда", callback_data=f"projteam_{project_id}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"delproj_{project_id}"),
        ],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu_projects")],
    ])

    await callback.message.edit_text(card, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


# ────────── Редактирование проекта ──────────

EDIT_FIELDS_KB = lambda pid: InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(text="Название", callback_data=f"editf_{pid}_title"),
        InlineKeyboardButton(text="Описание", callback_data=f"editf_{pid}_description"),
    ],
    [
        InlineKeyboardButton(text="Подписчики", callback_data=f"editf_{pid}_subscribers"),
    ],
    [InlineKeyboardButton(text="◀️ Назад", callback_data=f"viewproj_{pid}")],
])


@router.callback_query(F.data.startswith("editproj_"))
async def edit_project_start(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message:
        return
    project_id = int(callback.data.split("_")[1])
    repo = ProjectRepo(session)
    if not await repo.is_owner_or_manager(project_id, callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.message.edit_text(
        "✏️ Выберите поле для редактирования:",
        reply_markup=EDIT_FIELDS_KB(project_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("editf_"))
async def edit_project_field(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    parts = callback.data.split("_")
    project_id = int(parts[1])
    field = parts[2]

    prompts = {
        "title": "Введите новое название:",
        "description": "Введите новое описание:",
        "subscribers": "Введите новое количество подписчиков:",
    }

    await state.set_state(EditProjectFSM.waiting_value)
    await state.update_data(edit_project_id=project_id, edit_field=field)
    await callback.message.edit_text(prompts.get(field, "Введите новое значение:"))
    await callback.answer()


@router.message(EditProjectFSM.waiting_value)
async def on_edit_project_value(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.text or not message.from_user:
        return

    data = await state.get_data()

    # ── Team member addition ──
    if data.get("team_action") == "add":
        await _handle_team_add(message, session, state, data)
        return

    project_id = data["edit_project_id"]
    field = data["edit_field"]
    repo = ProjectRepo(session)

    if field == "title":
        value = sanitize_text(message.text, max_length=255)
        await repo.update_field(project_id, title=value)
    elif field == "description":
        value = sanitize_text(message.text, max_length=1000)
        await repo.update_field(project_id, description=value)
    elif field == "subscribers":
        count = validate_positive_int(message.text)
        if count is None:
            await fsm_reply(message, state, "⚠️ Введите корректное число:")
            return
        await repo.update_stats(project_id, count)

    await fsm_reply(message, state, "✅ Обновлено!")
    await state.clear()
    logger.info("User %d edited project %d field=%s", message.from_user.id, project_id, field)


async def _handle_team_add(
    message: Message, session: AsyncSession, state: FSMContext, data: dict
) -> None:
    from bot.db.models.project import TeamRole
    from bot.db.repositories.user_repo import UserRepo

    text = message.text.strip().lstrip("@")
    project_id = data["team_project_id"]
    role_str = data["team_role"]
    role = TeamRole.MANAGER if role_str == "manager" else TeamRole.VIEWER

    repo = ProjectRepo(session)
    user_repo = UserRepo(session)

    # Resolve user by username or ID
    target_user = None
    if text.isdigit():
        target_user = await user_repo.get(int(text))
    else:
        target_user = await user_repo.get_by_username(text)

    if not target_user:
        await fsm_reply(message, state,
            "⚠️ Пользователь не найден. Убедитесь, что он запускал бота.\n"
            "Введите @username или ID ещё раз:"
        )
        return

    try:
        await repo.add_team_member(project_id, target_user.user_id, role)
    except Exception:
        await fsm_reply(message, state, "⚠️ Пользователь уже в команде или произошла ошибка!", delete_user_msg=False)
        await state.clear()
        return

    role_label = "менеджер" if role == TeamRole.MANAGER else "наблюдатель"
    await fsm_reply(message, state, f"✅ @{target_user.username or target_user.user_id} добавлен как {role_label}.")
    await state.clear()


# ────────── Удаление проекта ──────────

@router.callback_query(F.data.startswith("delproj_"))
async def delete_project_confirm(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    project_id = callback.data.split("_")[1]
    await callback.message.edit_text(
        "⚠️ Вы уверены, что хотите удалить проект?\nВсе услуги будут деактивированы.",
        reply_markup=confirm_cancel_keyboard(f"delproj{project_id}"),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^delproj\d+_confirm$"))
async def delete_project_do(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    project_id = int(callback.data.replace("delproj", "").replace("_confirm", ""))
    repo = ProjectRepo(session)

    if not await repo.is_owner_or_manager(project_id, callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await repo.deactivate(project_id)

    # Деактивируем все услуги проекта
    svc_repo = ServiceRepo(session)
    services = await svc_repo.list_by_project(project_id)
    for svc in services:
        await svc_repo.deactivate(svc.service_id)

    await callback.message.edit_text("✅ Проект удалён.")
    await callback.answer()
    logger.info("User %d deleted project %d", callback.from_user.id, project_id)


@router.callback_query(F.data.regexp(r"^delproj\d+_cancel$"))
async def delete_project_cancel(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    await callback.message.edit_text("Удаление отменено.", reply_markup=back_keyboard("menu_projects"))
    await callback.answer()


# ────────── Услуги проекта (быстрый переход) ──────────

@router.callback_query(F.data.startswith("projservices_"))
async def project_services_list(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message:
        return
    project_id = int(callback.data.split("_")[1])
    svc_repo = ServiceRepo(session)
    services = await svc_repo.list_by_project(project_id)

    if not services:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить услугу", callback_data=f"addsvc_start_{project_id}")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data=f"viewproj_{project_id}")],
        ])
        await callback.message.edit_text("Услуг пока нет.", reply_markup=kb)
        await callback.answer()
        return

    lines = []
    buttons = []
    for s in services:
        lines.append(f"📋 <b>{s.title}</b> — {fmt_coin(s.price)}")
        buttons.append([
            InlineKeyboardButton(text=f"📋 {s.title}", callback_data=f"viewsvc_{s.service_id}")
        ])

    buttons.append([InlineKeyboardButton(text="➕ Добавить", callback_data=f"addsvc_start_{project_id}")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data=f"viewproj_{project_id}")])

    await callback.message.edit_text(
        f"📋 <b>Услуги проекта</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


# ────────── /boost ──────────

@router.message(Command("boost"))
async def cmd_boost(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    repo = ProjectRepo(session)
    projects = await repo.list_by_owner(message.from_user.id)
    if not projects:
        await message.answer("У вас нет проектов. Создайте через /addproject.")
        return

    rows = []
    for p in projects:
        emoji = "📢" if p.type.value == "channel" else "🤖" if p.type.value == "bot" else "💬"
        boosted = " 🚀" if p.is_boosted else ""
        rows.append([
            InlineKeyboardButton(
                text=f"{emoji} {p.title}{boosted}",
                callback_data=f"boost_pick_{p.project_id}",
            )
        ])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])

    await message.answer(
        "🚀 <b>Продвижение проекта</b>\n\n"
        "Выберите проект для продвижения в каталоге:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("boost_pick_"))
async def boost_pick(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    project_id = int(callback.data.split("_")[-1])
    repo = ProjectRepo(session)
    project = await repo.get(project_id)

    if not project or project.owner_id != callback.from_user.id:
        await callback.answer("Проект не найден", show_alert=True)
        return

    from bot.config import settings as cfg
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    if project.is_boosted and project.boost_until and project.boost_until > now:
        days_left = (project.boost_until - now).days
        status = f"✅ Активно ещё {days_left} дн. (до {fmt_date(project.boost_until)})"
    else:
        status = "❌ Не активно"

    text = (
        f"🚀 <b>Продвижение: {project.title}</b>\n\n"
        f"Статус: {status}\n\n"
        f"Стоимость: от {fmt_coin(cfg.min_boost_daily)}/день\n"
        "Продвигаемые проекты показываются первыми в каталоге.\n\n"
        "Выберите период:"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="7 дней", callback_data=f"boost_buy_{project_id}_7"),
            InlineKeyboardButton(text="14 дней", callback_data=f"boost_buy_{project_id}_14"),
            InlineKeyboardButton(text="30 дней", callback_data=f"boost_buy_{project_id}_30"),
        ],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")],
    ])

    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.regexp(r"^boost_buy_\d+_\d+$"))
async def boost_buy(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    parts = callback.data.split("_")
    project_id = int(parts[2])
    days = int(parts[3])

    from bot.config import settings as cfg
    from bot.db.repositories.user_repo import UserRepo
    from bot.db.repositories.wallet_repo import WalletRepo
    from bot.db.models.wallet import TransactionType
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal

    price = cfg.min_boost_daily * Decimal(days)

    user_repo = UserRepo(session)
    user = await user_repo.get(callback.from_user.id)
    if not user:
        await callback.answer("Ошибка", show_alert=True)
        return

    if user.balance < price:
        await callback.answer(
            f"Недостаточно средств. Нужно {fmt_coin(price)}, у вас {fmt_coin(user.balance)}",
            show_alert=True,
        )
        return

    repo = ProjectRepo(session)
    project = await repo.get(project_id)
    if not project or project.owner_id != callback.from_user.id:
        await callback.answer("Проект не найден", show_alert=True)
        return

    now = datetime.now(timezone.utc)
    if project.is_boosted and project.boost_until and project.boost_until > now:
        new_until = project.boost_until + timedelta(days=days)
    else:
        new_until = now + timedelta(days=days)

    user.balance -= price
    balance_after = user.balance

    wallet = WalletRepo(session)
    await wallet.create_tx(
        user_id=callback.from_user.id,
        tx_type=TransactionType.BOOST_PAYMENT,
        amount=-price,
        balance_before=balance_after + price,
        balance_after=balance_after,
        note=f"Буст проекта {project.title} на {days} дн.",
    )

    await repo.set_boost(project_id, until=new_until)

    await callback.message.edit_text(
        f"✅ Продвижение активировано!\n\n"
        f"Проект: <b>{project.title}</b>\n"
        f"Списано: {fmt_coin(price)}\n"
        f"Активно до: {fmt_date(new_until)}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")],
        ]),
    )
    await callback.answer("Буст активирован!")
    logger.info("User %d boosted project %d for %d days", callback.from_user.id, project_id, days)


# ────────── /team ──────────

@router.message(Command("team"))
async def cmd_team(message: Message, session: AsyncSession) -> None:
    if not message.from_user:
        return
    repo = ProjectRepo(session)
    projects = await repo.list_by_owner(message.from_user.id)
    if not projects:
        await message.answer("У вас нет проектов.")
        return

    rows = []
    for p in projects:
        rows.append([
            InlineKeyboardButton(
                text=f"👥 {p.title}", callback_data=f"projteam_{p.project_id}"
            )
        ])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_menu")])

    await message.answer(
        "👥 <b>Управление командой</b>\n\nВыберите проект:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("projteam_"))
async def project_team_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    project_id = int(callback.data.split("_")[1])
    repo = ProjectRepo(session)

    if not await repo.is_owner_or_manager(project_id, callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    project = await repo.get(project_id)
    if not project:
        await callback.answer("Проект не найден", show_alert=True)
        return

    team = await repo.get_team(project_id)

    from bot.db.repositories.user_repo import UserRepo
    user_repo = UserRepo(session)

    lines = [f"👥 <b>Команда: {project.title}</b>\n"]

    owner = await user_repo.get(project.owner_id)
    lines.append(f"👑 Владелец: @{owner.username or project.owner_id}")

    if team:
        for member in team:
            user = await user_repo.get(member.user_id)
            role_label = "📋 Менеджер" if member.role.value == "manager" else "👁 Наблюдатель"
            lines.append(f"{role_label}: @{user.username or member.user_id}")
    else:
        lines.append("\nВ команде пока никого.")

    rows = [
        [InlineKeyboardButton(text="➕ Добавить менеджера", callback_data=f"team_add_manager_{project_id}")],
        [InlineKeyboardButton(text="➕ Добавить наблюдателя", callback_data=f"team_add_viewer_{project_id}")],
    ]

    if team:
        for member in team:
            user = await user_repo.get(member.user_id)
            rows.append([
                InlineKeyboardButton(
                    text=f"🗑 @{user.username or member.user_id}",
                    callback_data=f"team_remove_{project_id}_{member.user_id}",
                )
            ])

    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data=f"viewproj_{project_id}")])

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^team_add_(manager|viewer)_\d+$"))
async def team_add_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    parts = callback.data.split("_")
    role = parts[2]
    project_id = int(parts[3])

    from bot.fsm.project import EditProjectFSM
    await state.set_state(EditProjectFSM.waiting_value)
    await state.update_data(
        team_action="add",
        team_role=role,
        team_project_id=project_id,
    )

    await callback.message.edit_text(
        f"Введите @username или Telegram ID пользователя для добавления как "
        f"{'менеджера' if role == 'manager' else 'наблюдателя'}:"
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^team_remove_\d+_\d+$"))
async def team_remove(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    parts = callback.data.split("_")
    project_id = int(parts[2])
    user_id = int(parts[3])

    repo = ProjectRepo(session)
    project = await repo.get(project_id)
    if not project or project.owner_id != callback.from_user.id:
        await callback.answer("Только владелец может удалять из команды", show_alert=True)
        return

    await repo.remove_team_member(project_id, user_id)
    await callback.answer("Удалён из команды")

    # Обновляем список
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    await project_team_view(callback, session)
