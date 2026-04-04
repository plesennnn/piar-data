from decimal import Decimal
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bot.db.base import Base


class Check(Base):
    __tablename__ = "checks"

    check_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    code: Mapped[str] = mapped_column(String(8), unique=True)
    amount_per_activation: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    max_activations: Mapped[int] = mapped_column(Integer)
    used_activations: Mapped[int] = mapped_column(Integer, default=0)
    commission_paid: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    creator: Mapped["User"] = relationship("User", lazy="selectin")  # noqa: F821
    activations: Mapped[list["CheckActivation"]] = relationship(
        "CheckActivation", back_populates="check", lazy="selectin"
    )


class CheckActivation(Base):
    __tablename__ = "check_activations"
    __table_args__ = (UniqueConstraint("check_id", "user_id"),)

    activation_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    check_id: Mapped[int] = mapped_column(Integer, ForeignKey("checks.check_id"))
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    activated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    amount_received: Mapped[Decimal] = mapped_column(Numeric(18, 8))

    check: Mapped["Check"] = relationship(
        "Check", back_populates="activations", lazy="selectin"
    )
    user: Mapped["User"] = relationship("User", lazy="selectin")  # noqa: F821
