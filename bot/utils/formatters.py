from decimal import Decimal
from datetime import datetime

from bot.config import settings
from bot.utils.constants import VIOLATION_TYPES, OUTDATED_STATS_BADGE


def fmt_coin(amount: Decimal) -> str:
    normalized = amount.normalize()
    if normalized == normalized.to_integral_value():
        return f"{int(normalized)} {settings.coin_name}"
    return f"{normalized} {settings.coin_name}"


def fmt_rating(rating: Decimal) -> str:
    stars = "⭐" * int(rating)
    return f"{stars} {rating}/5.0"


def fmt_date(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%d.%m.%Y %H:%M")


def fmt_project_card(
    title: str,
    username: str,
    project_type: str,
    subscribers: int,
    avg_rating: Decimal,
    total_deals: int,
    is_verified: bool,
    is_boosted: bool,
    is_pro: bool,
    stats_updated_at: datetime | None,
    description: str = "",
    stats_outdated_days: int = 0,
) -> str:
    badges = []
    if is_verified:
        badges.append("✅")
    if is_pro:
        badges.append("💎 PRO")
    if is_boosted:
        badges.append("🚀")

    badge_str = " ".join(badges)
    header = f"{'📢' if project_type == 'channel' else '🤖' if project_type == 'bot' else '💬'} <b>{title}</b> {badge_str}"

    lines = [
        header,
        f"@{username} · {project_type}",
        f"👥 {subscribers:,} подписчиков",
        f"⭐ {avg_rating}/5.0 · {total_deals} сделок",
    ]

    if stats_outdated_days >= 30:
        lines.append(OUTDATED_STATS_BADGE)

    if description:
        short = description[:150] + ("..." if len(description) > 150 else "")
        lines.append(f"\n{short}")

    if stats_updated_at:
        lines.append(f"\n📊 Обновлено: {fmt_date(stats_updated_at)}")

    return "\n".join(lines)


def fmt_service_card(
    title: str,
    description: str,
    price: Decimal,
    payment_methods: list[str],
    deadline_hours: int,
    vp_type: str | None = None,
) -> str:
    methods_map = {
        "internal": settings.coin_name,
        "stars": "⭐ Stars",
        "crypto": "🪙 Crypto",
    }
    methods_str = ", ".join(methods_map.get(m, m) for m in payment_methods)

    lines = [
        f"📋 <b>{title}</b>",
        f"💰 {fmt_coin(price)}",
        f"💳 {methods_str}",
        f"⏰ Срок: {deadline_hours}ч",
    ]

    if vp_type:
        label = "Взаимный пиар" if vp_type == "mutual" else "Платный ВП"
        lines.append(f"🤝 {label}")

    if description:
        short = description[:200] + ("..." if len(description) > 200 else "")
        lines.append(f"\n{short}")

    return "\n".join(lines)


def fmt_catalog_card(
    project_title: str,
    project_username: str,
    project_type: str,
    subscribers: int,
    avg_rating: Decimal,
    total_deals: int,
    is_verified: bool,
    is_boosted: bool,
    is_pro: bool,
    service_title: str,
    service_price: Decimal,
    payment_methods: list[str],
    deadline_hours: int,
    vp_type: str | None,
    service_description: str = "",
    stats_outdated_days: int = 0,
) -> str:
    badges = []
    if is_verified:
        badges.append("✅")
    if is_boosted:
        badges.append("🚀")
    if is_pro:
        badges.append("💎 PRO")
    badges_text = f" {' '.join(badges)}" if badges else ""

    type_icon = "📢" if project_type == "channel" else "🤖" if project_type == "bot" else "💬"
    methods_map = {
        "internal": settings.coin_name,
        "stars": "⭐ Stars",
        "crypto": "🪙 Crypto",
    }
    methods_str = ", ".join(methods_map.get(item, item) for item in payment_methods)
    vp_label = (
        "🤝 Взаимный пиар" if vp_type == "mutual"
        else "💸 Платный ВП" if vp_type == "paid_vp"
        else "—"
    )

    lines = [
        f"{type_icon} <b>{project_title}</b>{badges_text}",
        f"@{project_username}",
        f"👥 {subscribers:,} подписчиков",
        f"⭐ {avg_rating}/5.0 · {total_deals} сделок",
    ]

    if stats_outdated_days >= 30:
        lines.append(OUTDATED_STATS_BADGE)

    lines.extend([
        "",
        f"📋 <b>{service_title}</b>",
        f"💰 {fmt_coin(service_price)}",
        f"💳 {methods_str}",
        f"⏰ Срок: {deadline_hours}ч",
        f"🤝 ВП: {vp_label}",
    ])

    if service_description:
        short = service_description[:180] + ("..." if len(service_description) > 180 else "")
        lines.extend(["", short])

    return "\n".join(lines)


def fmt_deal_card(
    deal_id: int,
    status: str,
    amount: Decimal,
    commission: Decimal,
    service_title: str,
    buyer_username: str | None,
    seller_username: str | None,
    created_at: datetime,
    deadline_at: datetime | None = None,
) -> str:
    status_icons = {
        "PENDING": "🕐",
        "ACCEPTED": "✅",
        "IN_PROGRESS": "🔄",
        "DELIVERED": "📦",
        "COMPLETED": "✅",
        "DISPUTED": "⚠️",
        "CANCELLED": "❌",
        "EXPIRED": "⏰",
        "REFUNDED": "💸",
    }
    icon = status_icons.get(status, "❓")

    lines = [
        f"{icon} Сделка #{deal_id} — <b>{status}</b>",
        f"📋 {service_title}",
        f"💰 {fmt_coin(amount)} (комиссия: {fmt_coin(commission)})",
        f"👤 Покупатель: @{buyer_username or '—'}",
        f"👤 Продавец: @{seller_username or '—'}",
        f"📅 Создана: {fmt_date(created_at)}",
    ]

    if deadline_at:
        lines.append(f"⏰ Дедлайн: {fmt_date(deadline_at)}")

    return "\n".join(lines)


def fmt_profile(
    username: str | None,
    balance: Decimal,
    frozen_balance: Decimal,
    is_pro: bool,
    is_verified: bool,
    completed_deals: int,
    created_at: datetime,
) -> str:
    badges = []
    if is_verified:
        badges.append("✅ Верифицирован")
    if is_pro:
        badges.append("💎 PRO")

    lines = [
        f"👤 <b>Профиль</b> @{username or '—'}",
    ]
    if badges:
        lines.append(" · ".join(badges))

    lines.extend([
        f"\n💰 Баланс: {fmt_coin(balance)}",
        f"🔒 Заморожено: {fmt_coin(frozen_balance)}",
        f"📊 Завершённых сделок: {completed_deals}",
        f"📅 Регистрация: {fmt_date(created_at)}",
    ])

    return "\n".join(lines)


def fmt_wallet_tx(
    tx_type: str,
    amount: Decimal,
    balance_after: Decimal,
    note: str | None,
    created_at: datetime,
) -> str:
    type_labels = {
        "deposit": "📥 Пополнение",
        "withdrawal": "📤 Вывод",
        "deal_payment": "💳 Оплата сделки",
        "deal_receive": "💰 Получение по сделке",
        "commission": "📊 Комиссия",
        "check_create": "🎫 Создание чека",
        "check_activate": "🎁 Активация чека",
        "refund": "💸 Возврат",
        "referral_bonus": "👥 Реферальный бонус",
        "boost_payment": "🚀 Оплата продвижения",
        "pro_payment": "💎 Оплата PRO",
    }
    label = type_labels.get(tx_type, tx_type)
    sign = "+" if amount > 0 else ""

    lines = [
        f"{label}",
        f"{sign}{fmt_coin(amount)} → Баланс: {fmt_coin(balance_after)}",
    ]
    if note:
        lines.append(f"📝 {note}")
    lines.append(fmt_date(created_at))

    return "\n".join(lines)


def fmt_violation(violation_type: str) -> str:
    return VIOLATION_TYPES.get(violation_type, violation_type)


def fmt_ban_info(
    violation_type: str,
    reason: str,
    is_permanent: bool,
    ban_until: datetime | None,
    appeal_allowed: bool,
) -> str:
    lines = [
        f"🚫 <b>Блокировка</b>",
        f"Нарушение: {fmt_violation(violation_type)}",
        f"Причина: {reason}",
    ]
    if is_permanent:
        lines.append("Срок: <b>навсегда</b>")
    elif ban_until:
        lines.append(f"До: {fmt_date(ban_until)}")

    if appeal_allowed:
        lines.append("\n💬 Вы можете подать апелляцию: /appeal")
    return "\n".join(lines)
