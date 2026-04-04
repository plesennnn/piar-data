import enum
from decimal import Decimal
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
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


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [item.value for item in enum_cls]


class ProjectType(str, enum.Enum):
    CHANNEL = "channel"
    BOT = "bot"
    CHAT = "chat"


class TeamRole(str, enum.Enum):
    MANAGER = "manager"
    VIEWER = "viewer"


class Project(Base):
    __tablename__ = "projects"

    project_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    registrar_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    title: Mapped[str] = mapped_column(String(255))
    username: Mapped[str] = mapped_column(String(255))
    type: Mapped[ProjectType] = mapped_column(
        Enum(ProjectType, name="project_type", values_callable=_enum_values)
    )
    subscribers_count: Mapped[int] = mapped_column(Integer, default=0)
    stats_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, default="")
    cover_photo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    avg_rating: Mapped[Decimal] = mapped_column(Numeric(3, 2), default=Decimal("0"))
    total_deals: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_boosted: Mapped[bool] = mapped_column(Boolean, default=False)
    boost_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    owner: Mapped["User"] = relationship(  # noqa: F821
        "User", back_populates="projects", foreign_keys=[owner_id], lazy="selectin"
    )
    registrar: Mapped["User"] = relationship(  # noqa: F821
        "User", foreign_keys=[registrar_id], lazy="selectin"
    )
    services: Mapped[list["Service"]] = relationship(  # noqa: F821
        "Service", back_populates="project", lazy="selectin"
    )
    team_members: Mapped[list["ProjectTeam"]] = relationship(
        "ProjectTeam", back_populates="project", lazy="selectin"
    )


class ProjectTeam(Base):
    __tablename__ = "project_team"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(Integer, ForeignKey("projects.project_id"))
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))
    role: Mapped[TeamRole] = mapped_column(
        Enum(TeamRole, name="team_role", values_callable=_enum_values)
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped["Project"] = relationship(
        "Project", back_populates="team_members", lazy="selectin"
    )
    user: Mapped["User"] = relationship("User", lazy="selectin")  # noqa: F821
