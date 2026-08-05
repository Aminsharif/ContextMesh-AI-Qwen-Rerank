"""L2: admin_audit_logs table for privileged-action audit trail.

Revision ID: 20260508_l2_admin_audit_log
Revises: 20260507_m11_stage_idempotency
Create Date: 2026-05-08

Compliance reviewers (SOC2, GDPR data-subject requests) need a queryable
record of "who changed what, on whom, when" — `logger.info(...)` lines in
the route layer get rotated out and have no structured query surface.
This migration creates `admin_audit_logs`, a single tamper-evident table
that AdminAuditService writes to from each privileged service path.

Indexes are deliberately narrow:
  * `created_at` for time-window scans (the most common audit query)
  * `(actor_user_id, created_at)` for "what did admin X do recently?"
  * `(target_user_id, created_at)` for "who touched this user?"
  * `action` alone for "all role changes ever" sweeps

We avoid a generic GIN on `details_json` for now — too many columns
already, and the query patterns we know about all hit top-level
columns. Add later if/when audit dashboards need it.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "20260508_l2_admin_audit_log"
down_revision = "20260507_m11_stage_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_audit_logs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("actor_email", sa.String(length=320), nullable=True),
        sa.Column("target_user_id", sa.String(length=36), nullable=True),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("details_json", JSONB(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_admin_audit_logs_created_at",
        "admin_audit_logs",
        ["created_at"],
    )
    op.create_index(
        "ix_admin_audit_logs_actor_created",
        "admin_audit_logs",
        ["actor_user_id", "created_at"],
    )
    op.create_index(
        "ix_admin_audit_logs_target_created",
        "admin_audit_logs",
        ["target_user_id", "created_at"],
    )
    op.create_index(
        "ix_admin_audit_logs_action",
        "admin_audit_logs",
        ["action"],
    )
    op.create_index(
        "ix_admin_audit_logs_target_type",
        "admin_audit_logs",
        ["target_type"],
    )
    op.create_index(
        "ix_admin_audit_logs_request_id",
        "admin_audit_logs",
        ["request_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_admin_audit_logs_request_id", table_name="admin_audit_logs")
    op.drop_index("ix_admin_audit_logs_target_type", table_name="admin_audit_logs")
    op.drop_index("ix_admin_audit_logs_action", table_name="admin_audit_logs")
    op.drop_index("ix_admin_audit_logs_target_created", table_name="admin_audit_logs")
    op.drop_index("ix_admin_audit_logs_actor_created", table_name="admin_audit_logs")
    op.drop_index("ix_admin_audit_logs_created_at", table_name="admin_audit_logs")
    op.drop_table("admin_audit_logs")
