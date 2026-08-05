"""Add simhash column to child_nodes for near-duplicate suppression.

Revision ID: 20260512_add_simhash
Revises: 20260512_add_parent_fingerprint
Create Date: 2026-05-12

Identical or near-identical chunks (legal disclaimers, page headers,
boilerplate copyright notices) indexed across thousands of documents
cause retrieval to return the same content repeatedly, consuming LLM
context and degrading answer quality.

SimHash (64-bit) fingerprint stored per child allows the promotion stage
to suppress chunks that are >= 95% similar (hamming distance <= 3) to an
already-active chunk within the same tenant.

Scope is intentionally within-tenant only — cross-tenant comparison would
expose content existence across organizational boundaries.
"""
from alembic import op


revision = "20260512_add_simhash"
down_revision = "20260512_add_parent_fingerprint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE child_nodes ADD COLUMN IF NOT EXISTS simhash BIGINT"
    )
    # Partial index on active rows only — the dedup query only scans active
    # chunks in the tenant, so inactive/staging rows are irrelevant.
    # The (tenant_id, simhash) composite covers the WHERE + equality scan.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_child_nodes_simhash_tenant
        ON child_nodes (tenant_id, simhash)
        WHERE is_active = true AND simhash IS NOT NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_child_nodes_simhash_tenant")
    op.execute("ALTER TABLE child_nodes DROP COLUMN IF EXISTS simhash")
