import logging
from decimal import Decimal

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.service import VPType
from bot.db.repositories.project_repo import ProjectRepo
from bot.db.repositories.service_repo import ServiceRepo
from bot.fsm.service import AddServiceFSM, EditServiceFSM
from bot.keyboards.inline import back_keyboard, confirm_cancel_keyboard
from bot.utils.constants import MAX_SERVICES_PER_PROJECT
from bot.utils.formatters import fmt_coin, fmt_service_card
from bot.utils.chat_cleanup import fsm_reply, safe_delete
from bot.utils.validators import (
    sanitize_text,
    validate_non_negative_decimal,
    validate_positive_int,
    validate_tg_link,
)

logger = logging.getLogger(__name__)
router = Router(name="service")

PAYMENT_METHOD_LABELS = {
    "internal": "💰 Внутренний баланс",
    "stars": "⭐ Telegram Stars",
    "crypto": "🪙 Crypto",
}
PAYMENT_METHOD_ORDER = ("internal", "stars", "crypto")


def _project_picker_keyboard(projects) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"{'📢' if p.type.value == 'channel' else '🤖' if p.type.value == 'bot' else '💬'} {p.title}",
                callback_data=f"addsvc_pick_{p.project_id}",
            )
        ]
        for p in projects
    ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="addsvc_choose_cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _payment_methods_keyboard(
    selected: list[str] | None = None,
    prefix: str = "svcpm",
) -> InlineKeyboardMarkup:
    selected = selected or []
    rows = []
    for method in PAYMENT_METHOD_ORDER:
        mark = "✅ " if method in selected else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark}{PAYMENT_METHOD_LABELS[method]}",
                    callback_data=f"{prefix}_toggle_{method}",
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(text="✅ Готово", callback_data=f"{prefix}_done"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"{prefix}_cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _service_actions_keyboard(service_id: int, project_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"editsvc_{service_id}"),
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"delsvc_{service_id}"),
            ],
            [InlineKeyboardButton(text="◀️ К услугам проекта", callback_data=f"projservices_{project_id}")],
        ]
    )


def _edit_fields_keyboard(service_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Название", callback_data=f"editsvcf:{service_id}:title"),
                InlineKeyboardButton(text="Описание", callback_data=f"editsvcf:{service_id}:description"),
            ],
            [
                InlineKeyboardButton(text="Цена", callback_data=f"editsvcf:{service_id}:price"),
                InlineKeyboardButton(text="Срок (ч)", callback_data=f"editsvcf:{service_id}:deadline_hours"),
            ],
            [
                InlineKeyboardButton(
                    text="Методы оплаты",
                    callback_data=f"editsvcf:{service_id}:payment_methods",
                ),
                InlineKeyboardButton(text="Тип ВП", callback_data=f"editsvcf:{service_id}:vp_type"),
            ],
            [
                InlineKeyboardButton(
                    text="Пример фото",
                    callback_data=f"editsvcf:{service_id}:example_photo_url",
                )
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data=f"viewsvc_{service_id}")],
        ]
    )


def _parse_payment_methods(raw: str) -> list[str]:
    parts = [item.strip().lower() for item in raw.replace(";", ",").split(",")]
    parts = [item for item in parts if item]
    deduped: list[str] = []
    for item in parts:
        if item in PAYMENT_METHOD_LABELS and item not in deduped:
            deduped.append(item)
    return deduped


async def _start_add_service_for_project(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
    project_id: int,
) -> None:
    if not callback.from_user or not callback.message:
        return

    project_repo = ProjectRepo(session)
    service_repo = ServiceRepo(session)

    if not await project_repo.is_owner_or_manager(project_id, callback.from_user.id):
        await callback.answer("Нет доступа к проекту", show_alert=True)
        return
    if not await service_repo.can_create(project_id):
        await callback.answer(
            f"Достигнут лимит услуг ({MAX_SERVICES_PER_PROJECT}).",
            show_alert=True,
        )
        return

    await state.clear()
    await state.set_state(AddServiceFSM.waiting_title)
    await state.update_data(project_id=project_id)
    await callback.message.edit_text("Введите название услуги:")
    await callback.answer()


async def _can_manage_service(
    session: AsyncSession,
    user_id: int,
    service_id: int,
) -> tuple[bool, int | None]:
    service = await ServiceRepo(session).get(service_id)
    if not service:
        return False, None
    has_access = await ProjectRepo(session).is_owner_or_manager(service.project_id, user_id)
    return has_access, service.project_id


@router.message(Command("addservice"))
async def cmd_add_service(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return

    projects = await ProjectRepo(session).list_by_user(message.from_user.id)
    if not projects:
        await message.answer("Сначала добавьте проект через /addproject.")
        return

    await state.set_state(AddServiceFSM.choosing_project)
    await message.answer(
        "Выберите проект, для которого добавляем услугу:",
        reply_markup=_project_picker_keyboard(projects),
    )


@router.callback_query(AddServiceFSM.choosing_project, F.data == "addsvc_choose_cancel")
async def add_service_choose_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await callback.message.edit_text("Добавление услуги отменено.", reply_markup=back_keyboard())
    await callback.answer()


@router.callback_query(AddServiceFSM.choosing_project, F.data.startswith("addsvc_pick_"))
async def add_service_pick_project(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.data:
        return
    try:
        project_id = int(callback.data.split("_")[-1])
    except ValueError:
        await callback.answer("Некорректный проект", show_alert=True)
        return

    await _start_add_service_for_project(callback, session, state, project_id)


@router.callback_query(F.data.startswith("addsvc_start_"))
async def add_service_inline_start(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.data:
        return
    try:
        project_id = int(callback.data.split("_")[-1])
    except ValueError:
        await callback.answer("Некорректный проект", show_alert=True)
        return

    await _start_add_service_for_project(callback, session, state, project_id)


@router.message(AddServiceFSM.waiting_title)
async def on_add_service_title(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите название текстом.")
        return

    title = sanitize_text(message.text, max_length=255)
    if len(title) < 2:
        await fsm_reply(message, state, "Название слишком короткое. Попробуйте ещё раз:")
        return

    await state.update_data(title=title)
    await state.set_state(AddServiceFSM.waiting_description)
    await fsm_reply(message, state, "Введите описание услуги (до 2000 символов):")


@router.message(AddServiceFSM.waiting_description)
async def on_add_service_description(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите описание текстом.")
        return

    description = sanitize_text(message.text, max_length=2000)
    await state.update_data(description=description)
    await state.set_state(AddServiceFSM.waiting_price)
    await fsm_reply(message, state, "Введите цену услуги (например: 150 или 149.99):")


@router.message(AddServiceFSM.waiting_price)
async def on_add_service_price(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите цену числом.")
        return

    price = validate_non_negative_decimal(message.text)
    if price is None:
        await fsm_reply(message, state, "Некорректная цена. Введите число 0 или больше:")
        return

    await state.update_data(price=str(price), payment_methods=[])
    await state.set_state(AddServiceFSM.waiting_payment_methods)
    await safe_delete(message)
    await message.answer(
        "Выберите доступные способы оплаты:",
        reply_markup=_payment_methods_keyboard([]),
    )


@router.callback_query(AddServiceFSM.waiting_payment_methods, F.data.startswith("svcpm_"))
async def on_add_service_payment_methods(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data or not callback.message:
        return

    payload = callback.data[6:]
    data = await state.get_data()
    selected = list(data.get("payment_methods", []))

    if payload.startswith("toggle_"):
        method = payload[7:]
        if method not in PAYMENT_METHOD_LABELS:
            await callback.answer("Неизвестный метод", show_alert=True)
            return
        if method in selected:
            selected.remove(method)
        else:
            selected.append(method)

        ordered = [method for method in PAYMENT_METHOD_ORDER if method in selected]
        await state.update_data(payment_methods=ordered)
        await callback.message.edit_reply_markup(reply_markup=_payment_methods_keyboard(ordered))
        await callback.answer()
        return

    if payload == "done":
        if not selected:
            await callback.answer("Выберите минимум один метод оплаты.", show_alert=True)
            return
        await state.set_state(AddServiceFSM.waiting_deadline)
        await callback.message.edit_text(
            "Введите дедлайн выполнения в часах (например: 24):",
        )
        await callback.answer()
        return

    if payload == "cancel":
        await state.clear()
        await callback.message.edit_text("Добавление услуги отменено.", reply_markup=back_keyboard())
        await callback.answer()
        return

    await callback.answer()


@router.message(AddServiceFSM.waiting_deadline)
async def on_add_service_deadline(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите дедлайн числом.")
        return

    deadline = validate_positive_int(message.text)
    if deadline is None or deadline > 24 * 30:
        await fsm_reply(message, state, "Введите корректный дедлайн от 1 до 720 часов:")
        return

    await state.update_data(deadline_hours=deadline)
    await state.set_state(AddServiceFSM.waiting_vp_type)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🤝 Взаимный пиар", callback_data="svcvp_mutual")],
            [InlineKeyboardButton(text="💸 Платный ВП", callback_data="svcvp_paid_vp")],
            [InlineKeyboardButton(text="— Без ВП", callback_data="svcvp_none")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="svcvp_cancel")],
        ]
    )
    await safe_delete(message)
    await message.answer("Выберите тип ВП для услуги:", reply_markup=kb)


@router.callback_query(AddServiceFSM.waiting_vp_type, F.data.startswith("svcvp_"))
async def on_add_service_vp_type(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data or not callback.message:
        return

    choice = callback.data[6:]
    if choice == "cancel":
        await state.clear()
        await callback.message.edit_text("Добавление услуги отменено.", reply_markup=back_keyboard())
        await callback.answer()
        return

    if choice not in {"mutual", "paid_vp", "none"}:
        await callback.answer("Неизвестный тип ВП", show_alert=True)
        return

    await state.update_data(vp_type=None if choice == "none" else choice)
    await state.set_state(AddServiceFSM.waiting_example_photo)
    await callback.message.edit_text(
        "📸 Отправьте фото-пример, ссылку (https://t.me/...) или напишите «пропустить»:",
    )
    await callback.answer()


@router.message(AddServiceFSM.waiting_example_photo, F.photo)
async def on_add_service_example_photo_image(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    file_id = message.photo[-1].file_id
    await state.update_data(example_photo_url=file_id)
    await safe_delete(message)
    await _finish_example_photo_step(message, session, state)


@router.message(AddServiceFSM.waiting_example_photo)
async def on_add_service_example_photo(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not message.text:
        await message.answer("Отправьте фото, ссылку или «пропустить».")
        return

    text = message.text.strip()
    example_photo_url: str | None = None
    if text.lower() not in {"пропустить", "skip", "-"}:
        if not validate_tg_link(text):
            await message.answer(
                "Отправьте фото, ссылку https://t.me/... или «пропустить»:",
            )
            return
        example_photo_url = text

    await state.update_data(example_photo_url=example_photo_url)
    await safe_delete(message)
    await _finish_example_photo_step(message, session, state)


async def _finish_example_photo_step(
    message: Message, session: AsyncSession, state: FSMContext
) -> None:
    data = await state.get_data()

    project = await ProjectRepo(session).get(int(data["project_id"]))
    methods = ", ".join(PAYMENT_METHOD_LABELS[m] for m in data["payment_methods"])
    vp_text = {
        "mutual": "🤝 Взаимный пиар",
        "paid_vp": "💸 Платный ВП",
        None: "— Без ВП",
    }.get(data.get("vp_type"), "— Без ВП")

    summary = (
        "<b>Новая услуга</b>\n\n"
        f"Проект: <b>{project.title if project else data['project_id']}</b>\n"
        f"Название: {data['title']}\n"
        f"Цена: {fmt_coin(Decimal(data['price']))}\n"
        f"Оплата: {methods}\n"
        f"Дедлайн: {data['deadline_hours']}ч\n"
        f"Тип ВП: {vp_text}\n"
        f"Пример: {data.get('example_photo_url') or '—'}\n\n"
        f"{data['description']}"
    )
    await message.answer(summary, parse_mode="HTML", reply_markup=confirm_cancel_keyboard("addsvc"))
    await state.set_state(AddServiceFSM.confirm)


@router.callback_query(AddServiceFSM.confirm, F.data == "addsvc_confirm")
async def on_add_service_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.from_user or not callback.message:
        return

    data = await state.get_data()
    project_id = int(data["project_id"])
    if not await ProjectRepo(session).is_owner_or_manager(project_id, callback.from_user.id):
        await callback.answer("Нет доступа к проекту", show_alert=True)
        await state.clear()
        return

    repo = ServiceRepo(session)
    service = await repo.create(
        project_id=project_id,
        title=data["title"],
        description=data["description"],
        price=Decimal(data["price"]),
        payment_methods=data["payment_methods"],
        deadline_hours=int(data["deadline_hours"]),
        vp_type=VPType(data["vp_type"]) if data.get("vp_type") else None,
        example_photo_url=data.get("example_photo_url"),
    )
    await state.clear()

    await callback.message.edit_text(
        f"✅ Услуга <b>{service.title}</b> создана.\n"
        f"Цена: {fmt_coin(service.price)}\n"
        f"ID: {service.service_id}",
        parse_mode="HTML",
        reply_markup=_service_actions_keyboard(service.service_id, project_id),
    )
    await callback.answer("Услуга создана")
    logger.info(
        "User %d created service %d for project %d",
        callback.from_user.id,
        service.service_id,
        project_id,
    )


@router.callback_query(AddServiceFSM.confirm, F.data == "addsvc_cancel")
async def on_add_service_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await callback.message.edit_text("Добавление услуги отменено.", reply_markup=back_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("viewsvc_"))
async def view_service(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data or not callback.from_user or not callback.message:
        return
    try:
        service_id = int(callback.data.split("_")[-1])
    except ValueError:
        await callback.answer("Некорректный ID", show_alert=True)
        return

    service = await ServiceRepo(session).get(service_id)
    if not service:
        await callback.answer("Услуга не найдена", show_alert=True)
        return

    has_access = await ProjectRepo(session).is_owner_or_manager(
        service.project_id,
        callback.from_user.id,
    )
    if not has_access:
        await callback.answer("Нет доступа", show_alert=True)
        return

    text = fmt_service_card(
        title=service.title,
        description=service.description,
        price=service.price,
        payment_methods=service.payment_methods,
        deadline_hours=service.deadline_hours,
        vp_type=service.vp_type.value if service.vp_type else None,
    )
    if service.example_photo_url:
        text += f"\n\n🖼 Пример: {service.example_photo_url}"

    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=_service_actions_keyboard(service.service_id, service.project_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("editsvc_"))
async def edit_service_start(
    callback: CallbackQuery,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not callback.data or not callback.from_user or not callback.message:
        return
    try:
        service_id = int(callback.data.split("_")[-1])
    except ValueError:
        await callback.answer("Некорректный ID", show_alert=True)
        return

    has_access, project_id = await _can_manage_service(session, callback.from_user.id, service_id)
    if not has_access or project_id is None:
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.set_state(EditServiceFSM.choosing_field)
    await state.update_data(edit_service_id=service_id, edit_project_id=project_id)
    await callback.message.edit_text(
        "Выберите поле для редактирования услуги:",
        reply_markup=_edit_fields_keyboard(service_id),
    )
    await callback.answer()


@router.callback_query(EditServiceFSM.choosing_field, F.data.startswith("editsvcf:"))
async def edit_service_field(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data or not callback.message:
        return

    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректный формат", show_alert=True)
        return

    service_id = parts[1]
    field = parts[2]

    prompts = {
        "title": "Введите новое название:",
        "description": "Введите новое описание:",
        "price": "Введите новую цену (число):",
        "deadline_hours": "Введите новый дедлайн в часах:",
        "payment_methods": "Введите методы через запятую: internal,stars,crypto",
        "vp_type": "Введите тип ВП: mutual / paid_vp / none",
        "example_photo_url": "📸 Отправьте фото, ссылку https://t.me/... или «удалить»:",
    }

    if field not in prompts:
        await callback.answer("Неизвестное поле", show_alert=True)
        return

    await state.set_state(EditServiceFSM.waiting_value)
    await state.update_data(edit_service_id=int(service_id), edit_field=field)
    await callback.message.edit_text(prompts[field])
    await callback.answer()


@router.message(EditServiceFSM.waiting_value, F.photo)
async def on_edit_service_photo(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not message.from_user:
        return
    data = await state.get_data()
    if data.get("edit_field") != "example_photo_url":
        await message.answer("Для этого поля отправьте текст.")
        return
    service_id = int(data["edit_service_id"])
    has_access, _ = await _can_manage_service(session, message.from_user.id, service_id)
    if not has_access:
        await state.clear()
        await message.answer("Нет доступа к услуге.")
        return
    file_id = message.photo[-1].file_id
    await ServiceRepo(session).update_field(service_id, example_photo_url=file_id)
    await state.clear()
    await safe_delete(message)
    await message.answer("✅ Фото-пример обновлён.")


@router.message(EditServiceFSM.waiting_value)
async def on_edit_service_value(
    message: Message,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    if not message.text or not message.from_user:
        return

    data = await state.get_data()
    service_id = int(data["edit_service_id"])
    field = str(data["edit_field"])

    has_access, project_id = await _can_manage_service(session, message.from_user.id, service_id)
    if not has_access or project_id is None:
        await state.clear()
        await message.answer("Нет доступа к услуге.")
        return

    repo = ServiceRepo(session)
    text = message.text.strip()

    if field == "title":
        await repo.update_field(service_id, title=sanitize_text(text, max_length=255))
    elif field == "description":
        await repo.update_field(service_id, description=sanitize_text(text, max_length=2000))
    elif field == "price":
        price = validate_non_negative_decimal(text)
        if price is None:
            await fsm_reply(message, state, "Введите корректную цену (число 0 или больше):")
            return
        await repo.update_field(service_id, price=price)
    elif field == "deadline_hours":
        deadline = validate_positive_int(text)
        if deadline is None or deadline > 24 * 30:
            await message.answer("Введите дедлайн от 1 до 720 часов:")
            return
        await repo.update_field(service_id, deadline_hours=deadline)
    elif field == "payment_methods":
        methods = _parse_payment_methods(text)
        if not methods:
            await message.answer("Используйте значения: internal,stars,crypto")
            return
        await repo.update_field(service_id, payment_methods=methods)
    elif field == "vp_type":
        normalized = text.lower()
        if normalized not in {"mutual", "paid_vp", "none"}:
            await message.answer("Введите: mutual / paid_vp / none")
            return
        await repo.update_field(
            service_id,
            vp_type=VPType(normalized) if normalized != "none" else None,
        )
    elif field == "example_photo_url":
        if text.lower() in {"удалить", "delete", "-", "none"}:
            await repo.update_field(service_id, example_photo_url=None)
        elif validate_tg_link(text):
            await repo.update_field(service_id, example_photo_url=text)
        else:
            await message.answer("Некорректная ссылка. Нужен формат https://t.me/...")
            return

    await state.clear()
    await safe_delete(message)
    await message.answer(
        "✅ Услуга обновлена.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Открыть услугу", callback_data=f"viewsvc_{service_id}")],
                [InlineKeyboardButton(text="К услугам проекта", callback_data=f"projservices_{project_id}")],
            ]
        ),
    )
    logger.info(
        "User %d edited service %d field=%s",
        message.from_user.id,
        service_id,
        field,
    )


@router.callback_query(F.data.startswith("delsvc_"))
async def delete_service_confirm(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data or not callback.from_user or not callback.message:
        return

    try:
        service_id = int(callback.data.split("_")[-1])
    except ValueError:
        await callback.answer("Некорректный ID", show_alert=True)
        return

    has_access, _ = await _can_manage_service(session, callback.from_user.id, service_id)
    if not has_access:
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.message.edit_text(
        "⚠️ Удалить услугу? Она будет деактивирована и исчезнет из каталога.",
        reply_markup=confirm_cancel_keyboard(f"delsvc{service_id}"),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^delsvc\d+_confirm$"))
async def delete_service_do(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data or not callback.from_user or not callback.message:
        return

    service_id = int(callback.data.replace("delsvc", "").replace("_confirm", ""))
    has_access, project_id = await _can_manage_service(session, callback.from_user.id, service_id)
    if not has_access or project_id is None:
        await callback.answer("Нет доступа", show_alert=True)
        return

    await ServiceRepo(session).deactivate(service_id)
    await callback.message.edit_text(
        "✅ Услуга удалена.",
        reply_markup=back_keyboard(f"projservices_{project_id}"),
    )
    await callback.answer("Удалено")
    logger.info("User %d deleted service %d", callback.from_user.id, service_id)


@router.callback_query(F.data.regexp(r"^delsvc\d+_cancel$"))
async def delete_service_cancel(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.data or not callback.from_user or not callback.message:
        return

    service_id = int(callback.data.replace("delsvc", "").replace("_cancel", ""))
    has_access, project_id = await _can_manage_service(session, callback.from_user.id, service_id)
    if not has_access or project_id is None:
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.message.edit_text(
        "Удаление отменено.",
        reply_markup=back_keyboard(f"viewsvc_{service_id}"),
    )
    await callback.answer()
