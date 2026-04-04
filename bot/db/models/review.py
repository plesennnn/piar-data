from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bot.db.base import Base


class Review(Base):
    __tablename__ = "reviews"

    review_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    deal_id: Mapped[int] = mapped_column(Integer, ForeignKey("deals.deal_id"), unique=True)
    reviewer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    target_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.project_id")
    )
    rating: Mapped[int] = mapped_column(SmallInteger)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    deal: Mapped["Deal"] = relationship("Deal", lazy="selectin")  # noqa: F821
    reviewer: Mapped["User"] = relationship("User", lazy="selectin")  # noqa: F821
    target_project: Mapped["Project"] = relationship("Project", lazy="selectin")  # noqa: F821
