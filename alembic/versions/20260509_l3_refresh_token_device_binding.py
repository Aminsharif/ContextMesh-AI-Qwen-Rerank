"""L3: device binding columns on refresh_tokens.

Revision ID: 20260509_l3_refresh_device_bind
Revises: 20260508_l2_admin_audit_log
Create Date: 2026-05-09

Adds the columns AuthService needs to bind a refresh chain to a
specific device:

  * `device_fingerprint_hash` (sha256 hex) — set at first login from
    `sha256(user_agent || ip)`. On refresh, the candidate fingerprint
    must match or the chain is revoked.
  * `device_label` — UA-derived friendly string for the eventual
    "active sessions" UI. Best-effort, never security-load-bearing.
  * `last_seen_at` — updated at each successful refresh; powers the
    sessions UI ("active 2h ago") and lets ops sweep stale chains.

All three are nullable so:
  * existing rows keep working (no required value),
  * the feature can be flipped on/off without a re-migration via
    REFRESH_TOKEN_DEVICE_BINDING_ENABLED.
"""

from alembic import op
import sqlalchemy as sa


revision = "20260509_l3_refresh_device_bind"
down_revision = "20260508_l2_admin_audit_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "refresh_tokens",
        sa.Column("device_fingerprint_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "refresh_tokens",
        sa.Column("device_label", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "refresh_tokens",
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_refresh_tokens_device_fingerprint_hash",
        "refresh_tokens",
        ["device_fingerprint_hash"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_refresh_tokens_device_fingerprint_hash",
        table_name="refresh_tokens",
    )
    op.drop_column("refresh_tokens", "last_seen_at")
    op.drop_column("refresh_tokens", "device_label")
    op.drop_column("refresh_tokens", "device_fingerprint_hash")
