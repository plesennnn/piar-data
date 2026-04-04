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
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bot.db.base import Base


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [item.value for item in enum_cls]


class DealStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    IN_PROGRESS = "IN_PROGRESS"
    DELIVERED = "DELIVERED"
    COMPLETED = "COMPLETED"
    DISPUTED = "DISPUTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    REFUNDED = "REFUNDED"


class PaymentMethod(str, enum.Enum):
    INTERNAL = "internal"
    STARS = "stars"
    CRYPTO = "crypto"


class Deal(Base):
    __tablename__ = "deals"

    deal_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    buyer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    seller_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    service_id: Mapped[int] = mapped_column(Integer, ForeignKey("services.service_id"))
    status: Mapped[DealStatus] = mapped_column(
        Enum(DealStatus, name="deal_status", values_callable=_enum_values),
        default=DealStatus.PENDING,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    commission: Mapped[Decimal] = mapped_column(Numeric(18, 8), default=Decimal("0"))
    payment_method: Mapped[PaymentMethod] = mapped_column(
        Enum(PaymentMethod, name="payment_method", values_callable=_enum_values)
    )
    evidence_links: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default="{}"
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dispute_opened_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    buyer: Mapped["User"] = relationship(  # noqa: F821
        "User", foreign_keys=[buyer_id], lazy="selectin"
    )
    seller: Mapped["User"] = relationship(  # noqa: F821
        "User", foreign_keys=[seller_id], lazy="selectin"
    )
    service: Mapped["Service"] = relationship("Service", lazy="selectin")  # noqa: F821
