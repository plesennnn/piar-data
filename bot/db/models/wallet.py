import enum
from decimal import Decimal
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bot.db.base import Base


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [item.value for item in enum_cls]


class TransactionType(str, enum.Enum):
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    DEAL_PAYMENT = "deal_payment"
    DEAL_RECEIVE = "deal_receive"
    COMMISSION = "commission"
    CHECK_CREATE = "check_create"
    CHECK_ACTIVATE = "check_activate"
    REFUND = "refund"
    REFERRAL_BONUS = "referral_bonus"
    BOOST_PAYMENT = "boost_payment"
    PRO_PAYMENT = "pro_payment"


class WalletTransaction(Base):
    __tablename__ = "wallet_transactions"

    tx_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    type: Mapped[TransactionType] = mapped_column(
        Enum(TransactionType, name="transaction_type", values_callable=_enum_values)
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    balance_before: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    balance_after: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    related_deal_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("deals.deal_id"), nullable=True
    )
    related_check_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("checks.check_id"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped["User"] = relationship("User", lazy="selectin")  # noqa: F821
