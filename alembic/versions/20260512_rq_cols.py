"""Add retrieval quality metric columns to retrieval_logs.

Revision ID: 20260512_rq_cols
Revises: 20260512_add_simhash
Create Date: 2026-05-12

The existing retrieval_logs table buried actionable quality metrics inside
the request_flags JSON blob — impossible to aggregate efficiently without
parsing JSON per row. This migration promotes the most query-relevant
metrics to first-class indexed columns so the /retrieval/quality-metrics
endpoint can serve p50/p95 latency, failure rates, and rerank health
with a single SQL aggregate query instead of application-side JSON scanning.

New columns:
  retrieval_mode         TEXT    — "hybrid" | "dense_only" | "sparse_only"
  rerank_latency_ms      INTEGER — wall-clock ms for the BGE rerank step
  reranked_count         INTEGER — docs returned after reranking
  chunks_above_threshold INTEGER — docs that scored above effective_threshold
                                   before the target_count cap was applied
"""
from alembic import op


revision = "20260512_rq_cols"
down_revision = "20260512_add_simhash"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE retrieval_logs ADD COLUMN IF NOT EXISTS retrieval_mode TEXT")
    op.execute("ALTER TABLE retrieval_logs ADD COLUMN IF NOT EXISTS rerank_latency_ms INTEGER")
    op.execute("ALTER TABLE retrieval_logs ADD COLUMN IF NOT EXISTS reranked_count INTEGER")
    op.execute("ALTER TABLE retrieval_logs ADD COLUMN IF NOT EXISTS chunks_above_threshold INTEGER")

    # Index retrieval_mode for per-mode breakdown queries.
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_retrieval_logs_mode ON retrieval_logs (tenant_id, retrieval_mode, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_retrieval_logs_mode")
    op.execute("ALTER TABLE retrieval_logs DROP COLUMN IF EXISTS retrieval_mode")
    op.execute("ALTER TABLE retrieval_logs DROP COLUMN IF EXISTS rerank_latency_ms")
    op.execute("ALTER TABLE retrieval_logs DROP COLUMN IF EXISTS reranked_count")
    op.execute("ALTER TABLE retrieval_logs DROP COLUMN IF EXISTS chunks_above_threshold")
