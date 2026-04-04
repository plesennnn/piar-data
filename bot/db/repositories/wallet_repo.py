from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.wallet import TransactionType, WalletTransaction


class WalletRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_tx(
        self,
        user_id: int,
        tx_type: TransactionType,
        amount: Decimal,
        balance_before: Decimal,
        balance_after: Decimal,
        related_deal_id: int | None = None,
        related_check_id: int | None = None,
        note: str | None = None,
    ) -> WalletTransaction:
        tx = WalletTransaction(
            user_id=user_id,
            type=tx_type,
            amount=amount,
            balance_before=balance_before,
            balance_after=balance_after,
            related_deal_id=related_deal_id,
            related_check_id=related_check_id,
            note=note,
        )
        self.session.add(tx)
        await self.session.flush()
        return tx

    async def list_by_user(self, user_id: int, limit: int = 20) -> list[WalletTransaction]:
        result = await self.session.execute(
            select(WalletTransaction)
            .where(WalletTransaction.user_id == user_id)
            .order_by(WalletTransaction.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def sum_withdrawals_since(self, user_id: int, since: datetime) -> Decimal:
        result = await self.session.execute(
            select(func.coalesce(func.sum(-WalletTransaction.amount), 0))
            .where(
                WalletTransaction.user_id == user_id,
                WalletTransaction.type == TransactionType.WITHDRAWAL,
                WalletTransaction.amount < 0,
                WalletTransaction.created_at >= since,
            )
        )
        raw = result.scalar_one()
        if raw is None:
            return Decimal("0")
        return Decimal(raw)
