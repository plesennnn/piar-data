"""initial_schema

Revision ID: 001
Revises:
Create Date: 2026-03-04

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

project_type = postgresql.ENUM("channel", "bot", "chat", name="project_type", create_type=False)
team_role = postgresql.ENUM("manager", "viewer", name="team_role", create_type=False)
vp_type_enum = postgresql.ENUM("mutual", "paid_vp", name="vp_type", create_type=False)
deal_status = postgresql.ENUM(
    "PENDING", "ACCEPTED", "IN_PROGRESS", "DELIVERED",
    "COMPLETED", "DISPUTED", "CANCELLED", "EXPIRED", "REFUNDED",
    name="deal_status", create_type=False,
)
payment_method = postgresql.ENUM("internal", "stars", "crypto", name="payment_method", create_type=False)
target_type = postgresql.ENUM("user", "project", name="target_type", create_type=False)
violation_type = postgresql.ENUM(
    "STAT_FAKE", "DEAL_FRAUD", "VP_ABANDON", "FAKE_ACCOUNT",
    "RATING_MANIPULATION", "ABUSE_DISPUTE", "IMPERSONATION",
    "SPAM_REQUESTS", "TOS_VIOLATION",
    name="violation_type", create_type=False,
)
initiated_by = postgresql.ENUM("auto", "admin", "appeal_result", name="initiated_by", create_type=False)
report_status = postgresql.ENUM("pending", "reviewing", "confirmed", "rejected", name="report_status", create_type=False)
transaction_type = postgresql.ENUM(
    "deposit", "withdrawal", "deal_payment", "deal_receive",
    "commission", "check_create", "check_activate", "refund",
    "referral_bonus", "boost_payment", "pro_payment",
    name="transaction_type", create_type=False,
)


def upgrade() -> None:
    # Create enums
    project_type.create(op.get_bind(), checkfirst=True)
    team_role.create(op.get_bind(), checkfirst=True)
    vp_type_enum.create(op.get_bind(), checkfirst=True)
    deal_status.create(op.get_bind(), checkfirst=True)
    payment_method.create(op.get_bind(), checkfirst=True)
    target_type.create(op.get_bind(), checkfirst=True)
    violation_type.create(op.get_bind(), checkfirst=True)
    initiated_by.create(op.get_bind(), checkfirst=True)
    report_status.create(op.get_bind(), checkfirst=True)
    transaction_type.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "users",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(), nullable=True),
        sa.Column("balance", sa.Numeric(18, 8), server_default="0", nullable=False),
        sa.Column("frozen_balance", sa.Numeric(18, 8), server_default="0", nullable=False),
        sa.Column("is_verified", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("is_pro", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("pro_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ban_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_banned_permanent", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("completed_deals", sa.Integer(), server_default="0", nullable=False),
        sa.Column("dispute_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("referrer_id", sa.BigInteger(), nullable=True),
        sa.Column("tos_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
        sa.ForeignKeyConstraint(["referrer_id"], ["users.user_id"]),
    )

    op.create_table(
        "projects",
        sa.Column("project_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("registrar_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("username", sa.String(255), nullable=False),
        sa.Column("type", project_type, nullable=False),
        sa.Column("subscribers_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("stats_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("cover_photo_url", sa.Text(), nullable=True),
        sa.Column("avg_rating", sa.Numeric(3, 2), server_default="0", nullable=False),
        sa.Column("total_deals", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("is_verified", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("is_boosted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("boost_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("project_id"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["registrar_id"], ["users.user_id"]),
    )

    op.create_table(
        "project_team",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("role", team_role, nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "user_id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
    )

    op.create_table(
        "services",
        sa.Column("service_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("price", sa.Numeric(18, 8), nullable=False),
        sa.Column("payment_methods", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column("deadline_hours", sa.Integer(), server_default="24", nullable=False),
        sa.Column("vp_type", vp_type_enum, nullable=True),
        sa.Column("example_photo_url", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("service_id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"]),
    )

    op.create_table(
        "deals",
        sa.Column("deal_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("buyer_id", sa.BigInteger(), nullable=False),
        sa.Column("seller_id", sa.BigInteger(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("status", deal_status, server_default="PENDING", nullable=False),
        sa.Column("amount", sa.Numeric(18, 8), nullable=False),
        sa.Column("commission", sa.Numeric(18, 8), server_default="0", nullable=False),
        sa.Column("payment_method", payment_method, nullable=False),
        sa.Column("evidence_links", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispute_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("deal_id"),
        sa.ForeignKeyConstraint(["buyer_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["seller_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["service_id"], ["services.service_id"]),
    )

    op.create_table(
        "checks",
        sa.Column("check_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("creator_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("amount_per_activation", sa.Numeric(18, 8), nullable=False),
        sa.Column("max_activations", sa.Integer(), nullable=False),
        sa.Column("used_activations", sa.Integer(), server_default="0", nullable=False),
        sa.Column("commission_paid", sa.Numeric(18, 8), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("check_id"),
        sa.UniqueConstraint("code"),
        sa.ForeignKeyConstraint(["creator_id"], ["users.user_id"]),
    )

    op.create_table(
        "check_activations",
        sa.Column("activation_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("check_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("amount_received", sa.Numeric(18, 8), nullable=False),
        sa.PrimaryKeyConstraint("activation_id"),
        sa.UniqueConstraint("check_id", "user_id"),
        sa.ForeignKeyConstraint(["check_id"], ["checks.check_id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
    )

    op.create_table(
        "reviews",
        sa.Column("review_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("deal_id", sa.Integer(), nullable=False),
        sa.Column("reviewer_id", sa.BigInteger(), nullable=False),
        sa.Column("target_project_id", sa.Integer(), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("review_id"),
        sa.UniqueConstraint("deal_id"),
        sa.ForeignKeyConstraint(["deal_id"], ["deals.deal_id"]),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["target_project_id"], ["projects.project_id"]),
    )

    op.create_table(
        "ban_records",
        sa.Column("ban_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("target_type", target_type, nullable=False),
        sa.Column("target_id", sa.BigInteger(), nullable=False),
        sa.Column("violation_type", violation_type, nullable=False),
        sa.Column("initiated_by", initiated_by, nullable=False),
        sa.Column("admin_id", sa.BigInteger(), nullable=True),
        sa.Column("reason_text", sa.Text(), nullable=False),
        sa.Column("evidence_links", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("is_permanent", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("ban_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("visible_to_user", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("appeal_allowed", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("ban_id"),
        sa.ForeignKeyConstraint(["admin_id"], ["users.user_id"]),
    )

    op.create_table(
        "reports",
        sa.Column("report_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("reporter_id", sa.BigInteger(), nullable=False),
        sa.Column("target_id", sa.BigInteger(), nullable=False),
        sa.Column("violation_type", sa.Text(), nullable=False),
        sa.Column("evidence_links", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("status", report_status, server_default="pending", nullable=False),
        sa.Column("admin_decision", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resulted_in_ban", sa.Boolean(), server_default="false", nullable=False),
        sa.PrimaryKeyConstraint("report_id"),
        sa.ForeignKeyConstraint(["reporter_id"], ["users.user_id"]),
    )

    op.create_table(
        "appeals",
        sa.Column("appeal_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ban_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("appeal_text", sa.Text(), nullable=False),
        sa.Column("status", report_status, server_default="pending", nullable=False),
        sa.Column("admin_response", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("appeal_id"),
        sa.ForeignKeyConstraint(["ban_id"], ["ban_records.ban_id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
    )

    op.create_table(
        "wallet_transactions",
        sa.Column("tx_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("type", transaction_type, nullable=False),
        sa.Column("amount", sa.Numeric(18, 8), nullable=False),
        sa.Column("balance_before", sa.Numeric(18, 8), nullable=False),
        sa.Column("balance_after", sa.Numeric(18, 8), nullable=False),
        sa.Column("related_deal_id", sa.Integer(), nullable=True),
        sa.Column("related_check_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("tx_id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        sa.ForeignKeyConstraint(["related_deal_id"], ["deals.deal_id"]),
        sa.ForeignKeyConstraint(["related_check_id"], ["checks.check_id"]),
    )


def downgrade() -> None:
    op.drop_table("wallet_transactions")
    op.drop_table("appeals")
    op.drop_table("reports")
    op.drop_table("ban_records")
    op.drop_table("reviews")
    op.drop_table("check_activations")
    op.drop_table("checks")
    op.drop_table("deals")
    op.drop_table("services")
    op.drop_table("project_team")
    op.drop_table("projects")
    op.drop_table("users")

    transaction_type.drop(op.get_bind(), checkfirst=True)
    report_status.drop(op.get_bind(), checkfirst=True)
    initiated_by.drop(op.get_bind(), checkfirst=True)
    violation_type.drop(op.get_bind(), checkfirst=True)
    target_type.drop(op.get_bind(), checkfirst=True)
    payment_method.drop(op.get_bind(), checkfirst=True)
    deal_status.drop(op.get_bind(), checkfirst=True)
    vp_type_enum.drop(op.get_bind(), checkfirst=True)
    team_role.drop(op.get_bind(), checkfirst=True)
    project_type.drop(op.get_bind(), checkfirst=True)
