import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.db.models.deal import Deal, DealStatus, PaymentMethod
from bot.db.models.user import User
from bot.db.models.wallet import TransactionType
from bot.db.repositories.deal_repo import DealRepo
from bot.db.repositories.user_repo import UserRepo
from bot.db.repositories.wallet_repo import WalletRepo
from bot.utils.constants import DEAL_DEADLINE_BUFFER_HOURS

logger = logging.getLogger(__name__)


class EscrowService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.deals = DealRepo(session)
        self.users = UserRepo(session)
        self.wallet = WalletRepo(session)

    @staticmethod
    def _calc_commission_rate(seller: User) -> Decimal:
        if seller.is_pro and seller.is_verified:
            return settings.commission_verified_pro
        if seller.is_pro:
            return settings.commission_pro
        return settings.commission_normal

    def _calc_commission(self, amount: Decimal, seller: User) -> Decimal:
        return amount * self._calc_commission_rate(seller)

    @staticmethod
    def _ensure_status(deal: Deal, allowed: set[DealStatus]) -> None:
        if deal.status not in allowed:
            allowed_str = ", ".join(item.value for item in sorted(allowed, key=lambda x: x.value))
            raise ValueError(f"Deal status must be one of [{allowed_str}], got {deal.status.value}")

    async def _get_deal_required(self, deal_id: int) -> Deal:
        deal = await self.deals.get(deal_id)
        if not deal:
            raise ValueError("Deal not found")
        return deal

    async def accept_deal(self, deal_id: int, seller_id: int) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.PENDING})
        if deal.seller_id != seller_id:
            raise ValueError("Only seller can accept deal")

        buyer = await self.users.get(deal.buyer_id)
        seller = await self.users.get(deal.seller_id)
        if not buyer or not seller:
            raise ValueError("Buyer or seller not found")

        commission = self._calc_commission(deal.amount, seller)
        deadline_hours = (deal.service.deadline_hours if deal.service else 24) + DEAL_DEADLINE_BUFFER_HOURS
        deadline_at = datetime.now(timezone.utc) + timedelta(hours=deadline_hours)

        if deal.payment_method == PaymentMethod.INTERNAL:
            balance_before = buyer.balance
            await self.users.freeze(deal.buyer_id, deal.amount)
            await self.wallet.create_tx(
                user_id=deal.buyer_id,
                tx_type=TransactionType.DEAL_PAYMENT,
                amount=-deal.amount,
                balance_before=balance_before,
                balance_after=balance_before - deal.amount,
                related_deal_id=deal.deal_id,
                note="Заморозка средств по сделке",
            )

        await self.deals.mark_accepted(
            deal_id=deal.deal_id,
            commission=commission,
            deadline_at=deadline_at,
        )

        logger.info("Deal %d accepted by seller %d", deal.deal_id, seller_id)
        return await self._get_deal_required(deal_id)

    async def start_execution(self, deal_id: int, seller_id: int) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.ACCEPTED})
        if deal.seller_id != seller_id:
            raise ValueError("Only seller can start execution")
        await self.deals.mark_in_progress(deal_id)
        logger.info("Deal %d moved to IN_PROGRESS by seller %d", deal_id, seller_id)
        return await self._get_deal_required(deal_id)

    async def reject_pending(self, deal_id: int, seller_id: int) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.PENDING})
        if deal.seller_id != seller_id:
            raise ValueError("Only seller can reject pending deal")
        await self.deals.set_status(deal_id, DealStatus.CANCELLED)
        logger.info("Deal %d rejected by seller %d", deal_id, seller_id)
        return await self._get_deal_required(deal_id)

    async def cancel_pending(self, deal_id: int, buyer_id: int) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.PENDING})
        if deal.buyer_id != buyer_id:
            raise ValueError("Only buyer can cancel pending deal")
        await self.deals.set_status(deal_id, DealStatus.CANCELLED)
        logger.info("Deal %d cancelled by buyer %d", deal_id, buyer_id)
        return await self._get_deal_required(deal_id)

    async def mark_delivered(
        self,
        deal_id: int,
        seller_id: int,
        evidence_links: list[str] | None = None,
    ) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.ACCEPTED, DealStatus.IN_PROGRESS})
        if deal.seller_id != seller_id:
            raise ValueError("Only seller can mark delivered")

        links = evidence_links or []
        await self.deals.mark_delivered(deal_id, links)
        logger.info("Deal %d marked DELIVERED by seller %d", deal_id, seller_id)
        return await self._get_deal_required(deal_id)

    async def complete_deal(
        self,
        deal_id: int,
        buyer_id: int | None = None,
        auto: bool = False,
    ) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.DELIVERED})
        if not auto and deal.buyer_id != buyer_id:
            raise ValueError("Only buyer can confirm completion")

        buyer = await self.users.get(deal.buyer_id)
        seller = await self.users.get(deal.seller_id)
        if not buyer or not seller:
            raise ValueError("Buyer or seller not found")

        if deal.payment_method == PaymentMethod.INTERNAL:
            await self.users.release_frozen(deal.buyer_id, deal.amount)

            payout = deal.amount - deal.commission
            seller_before = seller.balance
            await self.users.update_balance(deal.seller_id, payout)
            await self.wallet.create_tx(
                user_id=deal.seller_id,
                tx_type=TransactionType.DEAL_RECEIVE,
                amount=payout,
                balance_before=seller_before,
                balance_after=seller_before + payout,
                related_deal_id=deal.deal_id,
                note="Зачисление по сделке",
            )

        await self.deals.mark_completed(deal_id)
        await self.users.increment_deals(deal.buyer_id)
        await self.users.increment_deals(deal.seller_id)

        logger.info("Deal %d completed (auto=%s)", deal_id, auto)
        return await self._get_deal_required(deal_id)

    async def resolve_dispute_to_buyer_refund(self, deal_id: int) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.DISPUTED})

        if deal.payment_method == PaymentMethod.INTERNAL:
            buyer = await self.users.get(deal.buyer_id)
            if not buyer:
                raise ValueError("Buyer not found")
            balance_before = buyer.balance
            await self.users.unfreeze(deal.buyer_id, deal.amount)
            await self.wallet.create_tx(
                user_id=deal.buyer_id,
                tx_type=TransactionType.REFUND,
                amount=deal.amount,
                balance_before=balance_before,
                balance_after=balance_before + deal.amount,
                related_deal_id=deal.deal_id,
                note="Возврат по решению спора",
            )

        await self.deals.set_status(deal_id, DealStatus.REFUNDED)
        logger.info("Deal %d disputed resolved in favor of buyer (REFUNDED)", deal_id)
        return await self._get_deal_required(deal_id)

    async def resolve_dispute_to_seller_complete(self, deal_id: int) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.DISPUTED})

        buyer = await self.users.get(deal.buyer_id)
        seller = await self.users.get(deal.seller_id)
        if not buyer or not seller:
            raise ValueError("Buyer or seller not found")

        if deal.payment_method == PaymentMethod.INTERNAL:
            await self.users.release_frozen(deal.buyer_id, deal.amount)

            payout = deal.amount - deal.commission
            seller_before = seller.balance
            await self.users.update_balance(deal.seller_id, payout)
            await self.wallet.create_tx(
                user_id=deal.seller_id,
                tx_type=TransactionType.DEAL_RECEIVE,
                amount=payout,
                balance_before=seller_before,
                balance_after=seller_before + payout,
                related_deal_id=deal.deal_id,
                note="Зачисление по решению спора",
            )

        await self.deals.mark_completed(deal_id)
        await self.users.increment_deals(deal.buyer_id)
        await self.users.increment_deals(deal.seller_id)

        logger.info("Deal %d disputed resolved in favor of seller (COMPLETED)", deal_id)
        return await self._get_deal_required(deal_id)

    async def resolve_dispute_partial_refund(
        self, deal_id: int, refund_percent: int,
    ) -> Deal:
        """Частичное возмещение: refund_percent% покупателю, остаток продавцу."""
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.DISPUTED})

        if not 1 <= refund_percent <= 99:
            raise ValueError("refund_percent must be between 1 and 99")

        buyer = await self.users.get(deal.buyer_id)
        seller = await self.users.get(deal.seller_id)
        if not buyer or not seller:
            raise ValueError("Buyer or seller not found")

        if deal.payment_method == PaymentMethod.INTERNAL:
            refund_amount = deal.amount * Decimal(refund_percent) / Decimal(100)
            seller_amount = deal.amount - refund_amount - deal.commission

            # Возврат части покупателю
            buyer_before = buyer.balance
            await self.users.unfreeze(deal.buyer_id, refund_amount)
            await self.wallet.create_tx(
                user_id=deal.buyer_id,
                tx_type=TransactionType.REFUND,
                amount=refund_amount,
                balance_before=buyer_before,
                balance_after=buyer_before + refund_amount,
                related_deal_id=deal.deal_id,
                note=f"Частичный возврат ({refund_percent}%) по решению спора",
            )

            # Оставшуюся часть (минус комиссия) продавцу
            remaining_frozen = deal.amount - refund_amount
            await self.users.release_frozen(deal.buyer_id, remaining_frozen)

            if seller_amount > 0:
                seller_before = seller.balance
                await self.users.update_balance(deal.seller_id, seller_amount)
                await self.wallet.create_tx(
                    user_id=deal.seller_id,
                    tx_type=TransactionType.DEAL_RECEIVE,
                    amount=seller_amount,
                    balance_before=seller_before,
                    balance_after=seller_before + seller_amount,
                    related_deal_id=deal.deal_id,
                    note=f"Частичная оплата ({100 - refund_percent}%) по решению спора",
                )

        await self.deals.mark_completed(deal_id)
        logger.info(
            "Deal %d disputed resolved with partial refund (%d%% to buyer)",
            deal_id, refund_percent,
        )
        return await self._get_deal_required(deal_id)

    async def expire_deal(self, deal_id: int, reason: str = "Системный таймаут") -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.PENDING, DealStatus.ACCEPTED, DealStatus.IN_PROGRESS})

        if deal.status in {DealStatus.ACCEPTED, DealStatus.IN_PROGRESS} and deal.payment_method == PaymentMethod.INTERNAL:
            buyer = await self.users.get(deal.buyer_id)
            if not buyer:
                raise ValueError("Buyer not found")
            balance_before = buyer.balance
            await self.users.unfreeze(deal.buyer_id, deal.amount)
            await self.wallet.create_tx(
                user_id=deal.buyer_id,
                tx_type=TransactionType.REFUND,
                amount=deal.amount,
                balance_before=balance_before,
                balance_after=balance_before + deal.amount,
                related_deal_id=deal.deal_id,
                note=reason,
            )

        await self.deals.set_status(deal_id, DealStatus.EXPIRED)
        logger.info("Deal %d expired. reason=%s", deal_id, reason)
        return await self._get_deal_required(deal_id)

    async def open_dispute(self, deal_id: int, buyer_id: int) -> Deal:
        deal = await self._get_deal_required(deal_id)
        self._ensure_status(deal, {DealStatus.DELIVERED})
        if deal.buyer_id != buyer_id:
            raise ValueError("Only buyer can open dispute")
        await self.deals.mark_disputed(deal_id)
        await self.users.increment_disputes(deal.seller_id)
        logger.info("Deal %d disputed by buyer %d", deal_id, buyer_id)
        return await self._get_deal_required(deal_id)
