"""add favorites table and notification settings

Revision ID: 002
Revises: 001
Create Date: 2026-03-04

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("notify_deals", sa.Boolean(), server_default="true", nullable=False))
    op.add_column("users", sa.Column("notify_checks", sa.Boolean(), server_default="true", nullable=False))
    op.add_column("users", sa.Column("notify_vp", sa.Boolean(), server_default="true", nullable=False))
    op.add_column("users", sa.Column("notify_system", sa.Boolean(), server_default="true", nullable=False))

    op.create_table(
        "favorites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "project_id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"]),
    )


def downgrade() -> None:
    op.drop_table("favorites")
    op.drop_column("users", "notify_system")
    op.drop_column("users", "notify_vp")
    op.drop_column("users", "notify_checks")
    op.drop_column("users", "notify_deals")
