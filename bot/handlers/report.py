import html
import re
from dataclasses import dataclass

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.ban import TargetType
from bot.db.repositories.ban_repo import BanRepo
from bot.db.repositories.project_repo import ProjectRepo
from bot.db.repositories.user_repo import UserRepo
from bot.fsm.report import ReportFSM
from bot.keyboards.inline import back_keyboard
from bot.utils.constants import VIOLATION_TYPES
from bot.utils.formatters import fmt_date
from bot.utils.chat_cleanup import fsm_reply, safe_delete
from bot.utils.validators import (
    external_target_id_from_username,
    normalize_username,
    sanitize_text,
    validate_tg_link,
    validate_tg_username,
)

router = Router(name="report")

_CANCEL_CB = "report_cancel"
_EVIDENCE_GROUP_URL = "https://t.me/piardata/5"
_EVIDENCE_LINK_RE = re.compile(
    r"^https?://t\.me/piardata/5(?:/\d+)?$",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ResolvedTarget:
    target_type: TargetType
    target_id: int
    label: str
    external_username: str | None = None


def _extract_links(raw: str) -> list[str]:
    links = [item.strip() for item in raw.replace(",", " ").split() if item.strip()]
    if not links:
        return []
    if any(not validate_tg_link(item) for item in links):
        return []
    deduped: list[str] = []
    for link in links:
        if link not in deduped:
            deduped.append(link)
    return deduped


def _links_from_required_group(links: list[str]) -> bool:
    return all(bool(_EVIDENCE_LINK_RE.match(item.strip())) for item in links)


def _esc(value: str) -> str:
    return html.escape(value, quote=False)


async def _resolve_target(
    session: AsyncSession,
    raw_target: str,
    for_report: bool,
) -> ResolvedTarget | None:
    value = raw_target.strip()
    users = UserRepo(session)
    projects = ProjectRepo(session)

    if validate_tg_username(value):
        username = normalize_username(value)
        project = await projects.get_by_username(username)
        if project and project.is_active:
            return ResolvedTarget(
                target_type=TargetType.PROJECT,
                target_id=project.project_id,
                label=f"@{project.username} ({project.title})",
            )
        user = await users.get_by_username(username)
        if user:
            return ResolvedTarget(
                target_type=TargetType.USER,
                target_id=user.user_id,
                label=f"@{user.username or username}",
            )
        return ResolvedTarget(
            target_type=TargetType.USER,
            target_id=external_target_id_from_username(username),
            label=f"@{username} (внешний)",
            external_username=username,
        )

    try:
        user_id = int(value)
    except ValueError:
        return None
    user = await users.get(user_id)
    label = f"ID {user_id}"
    if user and user.username:
        label = f"@{user.username} ({user_id})"
    return ResolvedTarget(
        target_type=TargetType.USER,
        target_id=user_id,
        label=label,
    )


async def _notify_admins_report(
    message: Message,
    report_id: int,
    reporter_id: int,
    target_label: str,
) -> None:
    text = (
        "🚨 <b>Новая жалоба</b>\n\n"
        f"Report: #{report_id}\n"
        f"Reporter: <code>{reporter_id}</code>\n"
        f"Target: {target_label}\n"
        "Откройте /admin_reports для обработки."
    )
    for admin_id in settings.admin_id_list:
        try:
            await message.bot.send_message(admin_id, text, parse_mode="HTML")
        except Exception:
            continue


def _status_label(raw: str) -> str:
    labels = {
        "pending": "на рассмотрении",
        "reviewing": "рассматривается",
        "confirmed": "подтверждена",
        "rejected": "отклонена",
    }
    return labels.get(raw, raw)


def _format_registry_card(target: ResolvedTarget, reports, bans) -> str:
    target_title = _esc(target.label.split(" (", 1)[0])
    target_id_text = str(target.target_id) if target.target_id > 0 else "external"

    if not reports and not bans:
        return (
            f"🟢 {target_title} / [{target_id_text}]\n"
            "Человек не найден в базе нарушений."
        )

    header = (
        f"🔴 {target_title} / [{target_id_text}]\n"
        "Человек есть в базе!\n"
    )

    primary_reason = "Нарушение правил"
    primary_description = "Есть записи в реестре."
    primary_proofs: list[str] = []

    if bans:
        latest = bans[0]
        code = latest.violation_type.value
        primary_reason = VIOLATION_TYPES.get(code, code)
        primary_description = latest.reason_text or "Подтверждённое нарушение."
        primary_proofs = latest.evidence_links or []
    elif reports:
        latest = reports[0]
        primary_reason = latest.violation_type or "Нарушение правил"
        primary_description = (
            f"Жалоба #{latest.report_id}, статус: {_status_label(latest.status.value)}."
        )
        if latest.admin_decision:
            primary_description += f" Решение: {latest.admin_decision}"
        primary_proofs = latest.evidence_links or []

    lines = [
        header,
        f"📌 Причина: {_esc(primary_reason)}",
        f"📖 Описание: {_esc(primary_description)}",
    ]
    if primary_proofs:
        lines.append("🔗 Доказательства: " + " ".join(primary_proofs[:3]))

    if reports:
        lines.append("")
        lines.append("📝 Жалобы:")
        for item in reports[:5]:
            reason = _esc(item.violation_type or "Нарушение правил")
            lines.append(
                f"• #{item.report_id} {reason} · {_status_label(item.status.value)} · {fmt_date(item.created_at)}"
            )

    if bans:
        lines.append("")
        lines.append("⛔ Блокировки:")
        for item in bans[:5]:
            code = item.violation_type.value
            reason = _esc(VIOLATION_TYPES.get(code, code))
            status = "PERM" if item.is_permanent else (
                f"до {fmt_date(item.ban_until)}" if item.ban_until else "active"
            )
            lines.append(f"• #{item.ban_id} {reason} · {status} · {fmt_date(item.created_at)}")

    lines.extend(["", "Наш чат: @piardata"])
    return "\n".join(lines)


async def _create_report(
    session: AsyncSession,
    message: Message,
    reporter_id: int,
    target: ResolvedTarget,
    reason: str,
    evidence_links: list[str],
    state: FSMContext | None = None,
) -> None:
    report = await BanRepo(session).create_report(
        reporter_id=reporter_id,
        target_id=target.target_id,
        violation_type=reason,
        evidence_links=evidence_links,
    )
    if state:
        await state.clear()
    await _notify_admins_report(
        message=message,
        report_id=report.report_id,
        reporter_id=reporter_id,
        target_label=target.label,
    )
    await message.answer(
        "✅ Жалоба отправлена.\n\n"
        f"ID: <b>#{report.report_id}</b>\n"
        f"Цель: {_esc(target.label)}\n"
        f"Причина: {_esc(reason)}\n"
        f"Доказательства: {len(evidence_links)}",
        parse_mode="HTML",
        reply_markup=back_keyboard("back_menu"),
    )


@router.message(Command("report"))
async def cmd_report(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user:
        return
    await state.clear()
    await state.set_state(ReportFSM.waiting_target)
    await message.answer(
        "Введите цель жалобы:\n"
        "• @username проекта/пользователя\n"
        "• или user_id",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=_CANCEL_CB)]]
        ),
    )


@router.callback_query(F.data == _CANCEL_CB)
async def report_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await callback.message.edit_text("Отправка жалобы отменена.", reply_markup=back_keyboard("back_menu"))
    await callback.answer()


@router.message(ReportFSM.waiting_target)
async def report_waiting_target(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.text:
        return
    target = await _resolve_target(session, message.text, for_report=True)
    if not target:
        await fsm_reply(message, state, "Не удалось определить цель. Укажите @username или user_id.")
        return
    await state.update_data(
        report_target_id=target.target_id,
        report_target_type=target.target_type.value,
        report_target_label=target.label,
    )
    await state.set_state(ReportFSM.waiting_violation)
    await safe_delete(message)
    await message.answer(
        "Опишите причину жалобы (свободный текст, минимум 5 символов):",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=_CANCEL_CB)]]
        ),
    )


@router.message(ReportFSM.waiting_violation)
async def report_waiting_violation(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    reason = sanitize_text(message.text.strip(), max_length=500)
    if len(reason) < 5:
        await fsm_reply(message, state, "Слишком короткое описание. Минимум 5 символов.")
        return
    await state.update_data(report_reason=reason)
    await state.set_state(ReportFSM.waiting_evidence)
    await safe_delete(message)
    await message.answer(
        "Отправьте ссылки-доказательства из нашей группы:\n"
        f"{_EVIDENCE_GROUP_URL}\n\n"
        "Можно одну или несколько ссылок, через пробел или запятую.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=_CANCEL_CB)]]
        ),
    )


@router.message(ReportFSM.waiting_evidence)
async def report_waiting_evidence(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not message.from_user or not message.text:
        return
    links = _extract_links(message.text)
    if not links:
        await fsm_reply(message, state, "Некорректные ссылки. Нужны ссылки формата https://t.me/...")
        return
    if not _links_from_required_group(links):
        await message.answer(
            "Нужны ссылки именно из нашей группы доказательств:\n"
            f"{_EVIDENCE_GROUP_URL}"
        )
        return
    data = await state.get_data()
    target_type_raw = str(data.get("report_target_type", "")).lower()
    target_type = TargetType.USER if target_type_raw == TargetType.USER.value else TargetType.PROJECT
    target = ResolvedTarget(
        target_type=target_type,
        target_id=int(data["report_target_id"]),
        label=str(data.get("report_target_label", f"ID {data['report_target_id']}")),
    )
    reason = str(data["report_reason"])
    await _create_report(
        session=session,
        message=message,
        reporter_id=message.from_user.id,
        target=target,
        reason=reason,
        evidence_links=links,
        state=state,
    )


@router.message(Command(commands=["list", "chek"]))
async def cmd_list_violations(message: Message, session: AsyncSession) -> None:
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        await message.answer("Формат: чек @username или /chek user_id")
        return
    target = await _resolve_target(session, args[1], for_report=False)
    if not target:
        await message.answer("Цель не найдена.")
        return

    rows = await BanRepo(session).list_public_bans_for_target(
        target_id=target.target_id,
        target_type=target.target_type,
        limit=20,
    )
    reports = await BanRepo(session).list_reports_for_target(
        target_id=target.target_id,
        limit=20,
    )
    card = _format_registry_card(target=target, reports=reports, bans=rows)
    await message.answer(card, reply_markup=back_keyboard("back_menu"))


@router.message(F.text.lower().startswith("чек "))
async def text_check(message: Message, session: AsyncSession) -> None:
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return
    target = await _resolve_target(session, args[1].strip(), for_report=False)
    if not target:
        await message.answer("Цель не найдена. Формат: чек @username")
        return
    rows = await BanRepo(session).list_public_bans_for_target(
        target_id=target.target_id,
        target_type=target.target_type,
        limit=20,
    )
    reports = await BanRepo(session).list_reports_for_target(
        target_id=target.target_id,
        limit=20,
    )
    card = _format_registry_card(target=target, reports=reports, bans=rows)
    await message.answer(card, reply_markup=back_keyboard("back_menu"))
