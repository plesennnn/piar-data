from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.ban import InitiatedBy, ReportStatus, TargetType, ViolationType
from bot.db.repositories.ban_repo import BanRepo
from bot.db.repositories.project_repo import ProjectRepo
from bot.keyboards.admin import admin_section_back_keyboard
from bot.utils.formatters import fmt_date

from .common import require_admin_callback, require_admin_message

router = Router(name="admin_reports")


async def _infer_target_type(session: AsyncSession, target_id: int) -> TargetType:
    if target_id < 0:
        return TargetType.USER
    project = await ProjectRepo(session).get(target_id)
    if project:
        return TargetType.PROJECT
    return TargetType.USER


def _parse_violation(raw: str) -> ViolationType:
    try:
        return ViolationType(raw.strip().upper())
    except ValueError:
        return ViolationType.TOS_VIOLATION


def _reports_keyboard(report_ids: list[int]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for report_id in report_ids[:20]:
        rows.append(
            [InlineKeyboardButton(text=f"Репорт #{report_id}", callback_data=f"admin_report_view_{report_id}")]
        )
    rows.append([InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_panel_reports")])
    rows.append([InlineKeyboardButton(text="◀️ В админ-панель", callback_data="admin_panel_refresh")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _report_resolve_keyboard(report_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить",
                    callback_data=f"admin_report_resolve_{report_id}_confirm",
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=f"admin_report_resolve_{report_id}_reject",
                ),
            ],
            [InlineKeyboardButton(text="◀️ К списку", callback_data="admin_panel_reports")],
        ]
    )


@router.message(Command("admin_reports"))
async def cmd_admin_reports(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    reports = await BanRepo(session).list_reports(status=ReportStatus.PENDING, limit=50)
    if not reports:
        await message.answer(
            "🚨 <b>Репорты</b>\n\nОткрытых репортов нет.",
            parse_mode="HTML",
            reply_markup=admin_section_back_keyboard(),
        )
        return

    lines = [
        f"#{item.report_id} · target:{item.target_id} · {item.violation_type} · {fmt_date(item.created_at)}"
        for item in reports[:20]
    ]
    await message.answer(
        "🚨 <b>Открытые репорты</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=_reports_keyboard([item.report_id for item in reports]),
    )


@router.callback_query(F.data == "admin_panel_reports")
async def admin_reports_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message:
        return
    if not await require_admin_callback(callback):
        return
    reports = await BanRepo(session).list_reports(status=ReportStatus.PENDING, limit=50)
    if not reports:
        await callback.message.edit_text(
            "🚨 <b>Репорты</b>\n\nОткрытых репортов нет.",
            parse_mode="HTML",
            reply_markup=admin_section_back_keyboard(),
        )
        await callback.answer()
        return

    lines = [
        f"#{item.report_id} · target:{item.target_id} · {item.violation_type} · {fmt_date(item.created_at)}"
        for item in reports[:20]
    ]
    await callback.message.edit_text(
        "🚨 <b>Открытые репорты</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=_reports_keyboard([item.report_id for item in reports]),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_report_view_\d+$"))
async def admin_report_view(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message or not callback.data:
        return
    if not await require_admin_callback(callback):
        return
    report_id = int(callback.data.replace("admin_report_view_", ""))
    report = await BanRepo(session).get_report(report_id)
    if not report:
        await callback.answer("Репорт не найден.", show_alert=True)
        return
    text = (
        f"🚨 <b>Репорт #{report.report_id}</b>\n\n"
        f"Статус: <b>{report.status.value}</b>\n"
        f"Reporter: <code>{report.reporter_id}</code>\n"
        f"Target: <code>{report.target_id}</code>\n"
        f"Тип нарушения: <code>{report.violation_type}</code>\n"
        f"Дата: {fmt_date(report.created_at)}\n\n"
        f"Ссылки: {'; '.join(report.evidence_links) if report.evidence_links else '—'}\n"
        f"Решение: {report.admin_decision or '—'}"
    )
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=_report_resolve_keyboard(report.report_id),
    )
    await callback.answer()


@router.callback_query(F.data.regexp(r"^admin_report_resolve_\d+_(confirm|reject)$"))
async def admin_report_resolve(callback: CallbackQuery, session: AsyncSession) -> None:
    if not callback.message or not callback.data:
        return
    if not await require_admin_callback(callback):
        return

    payload = callback.data.replace("admin_report_resolve_", "")
    report_raw, action = payload.rsplit("_", 1)
    report_id = int(report_raw)
    report = await BanRepo(session).get_report(report_id)
    if not report:
        await callback.answer("Репорт не найден.", show_alert=True)
        return

    if action == "confirm":
        if not report.resulted_in_ban:
            target_type = await _infer_target_type(session, report.target_id)
            await BanRepo(session).create_ban(
                target_type=target_type,
                target_id=report.target_id,
                violation_type=_parse_violation(report.violation_type),
                initiated_by=InitiatedBy.ADMIN,
                reason_text=f"Подтверждённый репорт #{report.report_id}",
                admin_id=callback.from_user.id if callback.from_user else None,
                evidence_links=report.evidence_links,
                is_permanent=False,
                appeal_allowed=target_type == TargetType.USER,
            )
        await BanRepo(session).set_report_status(
            report_id=report_id,
            status=ReportStatus.CONFIRMED,
            admin_decision="Подтверждено администратором",
            resulted_in_ban=True,
        )
        text = f"✅ Репорт #{report_id} подтверждён."
    else:
        await BanRepo(session).set_report_status(
            report_id=report_id,
            status=ReportStatus.REJECTED,
            admin_decision="Отклонено администратором",
            resulted_in_ban=False,
        )
        text = f"❌ Репорт #{report_id} отклонён."

    await callback.message.edit_text(text, reply_markup=admin_section_back_keyboard())
    await callback.answer("Сохранено")


@router.message(Command("admin_report"))
async def cmd_admin_report_resolve(message: Message, session: AsyncSession) -> None:
    if not await require_admin_message(message):
        return
    if not message.text:
        await message.answer("Формат: /admin_report report_id confirm|reject [решение]")
        return

    parts = message.text.split(maxsplit=3)
    if len(parts) < 3:
        await message.answer("Формат: /admin_report report_id confirm|reject [решение]")
        return
    try:
        report_id = int(parts[1])
    except ValueError:
        await message.answer("report_id должен быть числом.")
        return
    action = parts[2].strip().lower()
    decision = parts[3].strip() if len(parts) > 3 else None
    if action not in {"confirm", "reject"}:
        await message.answer("Действие должно быть confirm или reject.")
        return

    report = await BanRepo(session).get_report(report_id)
    if not report:
        await message.answer("Репорт не найден.")
        return

    if action == "confirm":
        if not report.resulted_in_ban:
            target_type = await _infer_target_type(session, report.target_id)
            await BanRepo(session).create_ban(
                target_type=target_type,
                target_id=report.target_id,
                violation_type=_parse_violation(report.violation_type),
                initiated_by=InitiatedBy.ADMIN,
                reason_text=f"Подтверждённый репорт #{report.report_id}",
                admin_id=message.from_user.id if message.from_user else None,
                evidence_links=report.evidence_links,
                is_permanent=False,
                appeal_allowed=target_type == TargetType.USER,
            )
        await BanRepo(session).set_report_status(
            report_id=report_id,
            status=ReportStatus.CONFIRMED,
            admin_decision=decision or "Подтверждено администратором",
            resulted_in_ban=True,
        )
        await message.answer(f"✅ Репорт #{report_id} подтверждён.")
        return

    await BanRepo(session).set_report_status(
        report_id=report_id,
        status=ReportStatus.REJECTED,
        admin_decision=decision or "Отклонено администратором",
        resulted_in_ban=False,
    )
    await message.answer(f"❌ Репорт #{report_id} отклонён.")
