import enum
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bot.db.base import Base


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [item.value for item in enum_cls]


class TargetType(str, enum.Enum):
    USER = "user"
    PROJECT = "project"


class ViolationType(str, enum.Enum):
    STAT_FAKE = "STAT_FAKE"
    DEAL_FRAUD = "DEAL_FRAUD"
    VP_ABANDON = "VP_ABANDON"
    FAKE_ACCOUNT = "FAKE_ACCOUNT"
    RATING_MANIPULATION = "RATING_MANIPULATION"
    ABUSE_DISPUTE = "ABUSE_DISPUTE"
    IMPERSONATION = "IMPERSONATION"
    SPAM_REQUESTS = "SPAM_REQUESTS"
    TOS_VIOLATION = "TOS_VIOLATION"


class InitiatedBy(str, enum.Enum):
    AUTO = "auto"
    ADMIN = "admin"
    APPEAL_RESULT = "appeal_result"


class ReportStatus(str, enum.Enum):
    PENDING = "pending"
    REVIEWING = "reviewing"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class BanRecord(Base):
    __tablename__ = "ban_records"

    ban_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_type: Mapped[TargetType] = mapped_column(
        Enum(TargetType, name="target_type", values_callable=_enum_values)
    )
    target_id: Mapped[int] = mapped_column(BigInteger)
    violation_type: Mapped[ViolationType] = mapped_column(
        Enum(ViolationType, name="violation_type", values_callable=_enum_values)
    )
    initiated_by: Mapped[InitiatedBy] = mapped_column(
        Enum(InitiatedBy, name="initiated_by", values_callable=_enum_values)
    )
    admin_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.user_id"), nullable=True
    )
    reason_text: Mapped[str] = mapped_column(Text)
    evidence_links: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default="{}"
    )
    is_permanent: Mapped[bool] = mapped_column(Boolean, default=False)
    ban_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    visible_to_user: Mapped[bool] = mapped_column(Boolean, default=True)
    appeal_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    admin: Mapped["User | None"] = relationship("User", lazy="selectin")  # noqa: F821


class Report(Base):
    __tablename__ = "reports"

    report_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reporter_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    target_id: Mapped[int] = mapped_column(BigInteger)
    violation_type: Mapped[str] = mapped_column(Text)
    evidence_links: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default="{}"
    )
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, name="report_status", values_callable=_enum_values),
        default=ReportStatus.PENDING,
    )
    admin_decision: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resulted_in_ban: Mapped[bool] = mapped_column(Boolean, default=False)

    reporter: Mapped["User"] = relationship("User", lazy="selectin")  # noqa: F821


class Appeal(Base):
    __tablename__ = "appeals"

    appeal_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ban_id: Mapped[int] = mapped_column(Integer, ForeignKey("ban_records.ban_id"))
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    appeal_text: Mapped[str] = mapped_column(Text)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, name="report_status", values_callable=_enum_values),
        default=ReportStatus.PENDING,
    )
    admin_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    ban_record: Mapped["BanRecord"] = relationship("BanRecord", lazy="selectin")
    user: Mapped["User"] = relationship("User", lazy="selectin")  # noqa: F821
