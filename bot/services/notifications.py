import logging
from datetime import datetime
from decimal import Decimal
from typing import Iterable

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup

from bot.utils.formatters import fmt_coin

logger = logging.getLogger(__name__)


class NotificationService:
    def __init__(self, bot: Bot):
        self.bot = bot

    async def _send(
        self,
        user_id: int,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        try:
            await self.bot.send_message(
                chat_id=user_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            return True
        except Exception as exc:
            logger.warning("Failed to send notification to %d: %s", user_id, exc)
            return False

    @staticmethod
    def _fmt_user(username: str | None, user_id: int) -> str:
        return f"@{username}" if username else f"ID {user_id}"

    async def notify_new_deal_request(
        self,
        seller_id: int,
        deal_id: int,
        service_title: str,
        amount: Decimal,
        payment_method: str,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        return await self._send(
            seller_id,
            "📥 <b>Новая заявка</b>\n\n"
            f"Сделка: #{deal_id}\n"
            f"Услуга: <b>{service_title}</b>\n"
            f"Сумма: {fmt_coin(amount)}\n"
            f"Метод: {payment_method}",
            reply_markup=reply_markup,
        )

    async def notify_deal_accepted(
        self,
        buyer_id: int,
        deal_id: int,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        return await self._send(
            buyer_id,
            f"✅ Заявка #{deal_id} принята продавцом.",
            reply_markup=reply_markup,
        )

    async def notify_deal_rejected(self, buyer_id: int, deal_id: int) -> bool:
        return await self._send(buyer_id, f"❌ Заявка #{deal_id} отклонена продавцом.")

    async def notify_deal_cancelled_by_buyer(self, seller_id: int, deal_id: int) -> bool:
        return await self._send(seller_id, f"ℹ️ Покупатель отменил заявку #{deal_id}.")

    async def notify_deadline_reminder(
        self,
        seller_id: int,
        deal_id: int,
        deadline_at: datetime | None,
    ) -> bool:
        deadline_text = deadline_at.strftime("%d.%m.%Y %H:%M") if deadline_at else "скоро"
        return await self._send(
            seller_id,
            "⏰ <b>Напоминание о дедлайне</b>\n\n"
            f"Сделка: #{deal_id}\n"
            f"Дедлайн: {deadline_text}\n"
            "До дедлайна осталось менее 6 часов.",
        )

    async def notify_deal_delivered(
        self,
        buyer_id: int,
        deal_id: int,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        return await self._send(
            buyer_id,
            f"📦 Сделка #{deal_id} отмечена как DELIVERED.",
            reply_markup=reply_markup,
        )

    async def notify_deal_completed_to_seller(self, seller_id: int, deal_id: int) -> bool:
        return await self._send(
            seller_id,
            f"💰 Сделка #{deal_id} завершена. Средства зачислены.",
        )

    async def notify_deal_timeout_to_parties(
        self,
        buyer_id: int,
        seller_id: int,
        deal_id: int,
        reason: str,
    ) -> None:
        text = (
            "⌛ <b>Сделка закрыта по таймауту</b>\n\n"
            f"Сделка: #{deal_id}\n"
            f"Причина: {reason}\n"
            "Средства возвращены согласно правилам платформы."
        )
        await self._send(buyer_id, text)
        await self._send(seller_id, text)

    async def notify_deal_autocomplete_to_parties(
        self,
        buyer_id: int,
        seller_id: int,
        deal_id: int,
    ) -> None:
        text = (
            "✅ <b>Автоподтверждение сделки</b>\n\n"
            f"Сделка: #{deal_id}\n"
            "Покупатель не подтвердил вручную в срок, сделка завершена автоматически."
        )
        await self._send(buyer_id, text)
        await self._send(seller_id, text)

    async def notify_dispute_opened_to_admins(
        self,
        admin_ids: Iterable[int],
        deal_id: int,
        buyer_id: int,
        seller_id: int,
        amount: Decimal,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        text = (
            f"⚠️ Открыт спор по сделке #{deal_id}\n"
            f"buyer: {buyer_id}\n"
            f"seller: {seller_id}\n"
            f"amount: {amount}"
        )
        for admin_id in admin_ids:
            await self._send(admin_id, text, reply_markup=reply_markup)

    async def notify_dispute_result(
        self,
        buyer_id: int,
        seller_id: int,
        deal_id: int,
        decision_text: str,
    ) -> None:
        text = f"⚖️ Спор по сделке #{deal_id} рассмотрен.\n{decision_text}"
        await self._send(buyer_id, text)
        await self._send(seller_id, text)

    async def notify_balance_topped_up(
        self,
        user_id: int,
        amount: Decimal,
        balance_after: Decimal,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        return await self._send(
            user_id,
            "💰 <b>Баланс пополнен</b>\n\n"
            f"Сумма: {fmt_coin(amount)}\n"
            f"Новый баланс: {fmt_coin(balance_after)}",
            reply_markup=reply_markup,
        )

    async def notify_vp_request(
        self,
        owner_id: int,
        deal_id: int,
        source_project_title: str,
        source_project_username: str,
        service_title: str,
        vp_type_label: str,
        amount: Decimal,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> bool:
        return await self._send(
            owner_id,
            "🔔 <b>Запрос ВП</b>\n\n"
            f"Сделка: #{deal_id}\n"
            f"От проекта: <b>{source_project_title}</b> (@{source_project_username})\n"
            f"Услуга: <b>{service_title}</b>\n"
            f"Тип: {vp_type_label}\n"
            f"Сумма: {fmt_coin(amount)}",
            reply_markup=reply_markup,
        )

    async def notify_check_activated_progress(
        self,
        creator_id: int,
        check_code: str,
        activator_id: int,
        activator_username: str | None,
        amount: Decimal,
        used_activations: int,
        max_activations: int,
    ) -> bool:
        if creator_id == activator_id:
            return True
        remaining = max(max_activations - used_activations, 0)
        return await self._send(
            creator_id,
            "🎫 <b>Ваш чек активирован</b>\n\n"
            f"Код: <code>{check_code}</code>\n"
            f"👤 Активировал: {self._fmt_user(activator_username, activator_id)}\n"
            f"💰 Выплачено: {fmt_coin(amount)}\n"
            f"📊 Активаций: {used_activations}/{max_activations}\n"
            f"Осталось: {remaining}",
        )

    async def notify_stats_outdated(self, owner_id: int, project_title: str, days: int) -> bool:
        return await self._send(
            owner_id,
            f"⚠️ Данные проекта <b>{project_title}</b> не обновлялись {days} дней.",
        )

    async def notify_project_photo_unavailable(self, owner_id: int, project_title: str) -> bool:
        return await self._send(
            owner_id,
            f"🖼 Фото проекта <b>{project_title}</b> больше недоступно и было очищено.",
        )

    async def notify_project_hidden_from_catalog(self, owner_id: int, project_title: str, days: int) -> bool:
        return await self._send(
            owner_id,
            "🚫 <b>Проект скрыт из каталога</b>\n\n"
            f"Проект: <b>{project_title}</b>\n"
            f"Данные не обновлялись {days} дней.\n"
            "Обновите статистику проекта, чтобы снова отображаться в каталоге.",
        )
