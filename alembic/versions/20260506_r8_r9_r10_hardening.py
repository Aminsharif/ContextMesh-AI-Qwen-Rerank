"""R8/R9/R10 hardening: refresh-token chain expiry column.

Revision ID: 20260506_r8_r9_r10_hardening
Revises: 20260505_r3_r6_hardening
Create Date: 2026-05-06

R8 (email verification expiry) and R10 (runtime_state_store Redis-required
mode) are pure code changes — no schema impact. R9 adds a `chain_iat`
column to `refresh_tokens` so the absolute deadline of a refresh chain is
trustable from the row, not just the JWT claim.

Backfill semantics
------------------
* `chain_iat` is nullable. Pre-migration rows get NULL; the auth code
  falls back to the JWT `iat`/`chain_iat` claim for those, then degrades
  gracefully to no enforcement when neither exists. The first time a
  user refreshes after this migration ships, the new row carries an
  authoritative `chain_iat` and absolute expiry kicks in.
* Active sessions are NOT forcibly logged out — that would be hostile.
  The 30d window starts from the *next* refresh for legacy chains.
"""

from alembic import op
import sqlalchemy as sa


revision = "20260506_r8_r9_r10_hardening"
down_revision = "20260505_r3_r6_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "refresh_tokens",
        sa.Column("chain_iat", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("refresh_tokens", "chain_iat")
