"""M11: per-stage idempotency for indexing_jobs.

Revision ID: 20260507_m11_stage_idempotency
Revises: 20260506_r8_r9_r10_hardening
Create Date: 2026-05-07

The previous design recorded only `current_stage` + `resume_from_stage`,
so a worker that died after stage 5/8 would re-run all 8 stages on
retry — wasting embedding API spend. This migration adds a JSONB
`stage_completion_states` column to indexing_jobs holding per-stage
completion records:

    {
      "raw":        {"completed_at": "...", "fingerprint": "<sha>"},
      "extracted":  {"completed_at": "...", "fingerprint": "<sha>"},
      ...
    }

The fingerprint anchors the record to a specific source state. If the
file is re-uploaded (different fingerprint), the recorded entries
become stale and the worker re-runs the affected stages.

Backfill: column is nullable; existing in-flight jobs see NULL on next
retry, which the worker treats as "no completion record" and falls back
to the artifact-based skip already in place. No data loss.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "20260507_m11_stage_idempotency"
down_revision = "20260506_r8_r9_r10_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "indexing_jobs",
        sa.Column("stage_completion_states", JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("indexing_jobs", "stage_completion_states")
