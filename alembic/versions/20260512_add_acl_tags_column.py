"""Add dedicated acl_tags TEXT[] column to child_nodes with GIN index.

Revision ID: 20260512_add_acl_tags_column
Revises: 20260510_l7_cascade_fks
Create Date: 2026-05-12

The previous design stored ACL tags inside the metadata_json JSONB blob.
Every retrieval query that enforced ACL had to evaluate:
    metadata_json->'acl_tags' ? :tag
against every child_node row in the tenant — no index path exists for a
single key inside a JSONB blob, so the planner falls back to a sequential
scan. At ~35k+ rows per tenant this routinely exceeded the 8-second
retrieval timeout in production.

This migration promotes acl_tags to a first-class TEXT[] column so a
GIN index can cover it. The retrieval filter changes from N individual
JSONB `?` probes to a single array overlap:
    c.acl_tags && ARRAY[...] -- uses GIN, O(log n)
"""
from alembic import op


revision = "20260512_add_acl_tags_column"
down_revision = "20260510_l7_cascade_fks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add the column with an empty-array default so existing rows are
    # immediately valid (non-NULL) without a full table rewrite.
    op.execute(
        "ALTER TABLE child_nodes ADD COLUMN IF NOT EXISTS acl_tags TEXT[] NOT NULL DEFAULT '{}'"
    )

    # Backfill from the existing JSONB source. The expression
    # ARRAY(SELECT jsonb_array_elements_text(...)) returns an empty array
    # when the key is absent or null, matching the column default.
    op.execute(
        """
        UPDATE child_nodes
        SET acl_tags = ARRAY(
            SELECT jsonb_array_elements_text(metadata_json->'acl_tags')
        )
        WHERE metadata_json ? 'acl_tags'
          AND jsonb_typeof(metadata_json->'acl_tags') = 'array'
        """
    )

    # GIN index enables the && (overlap) operator used in retrieval filters.
    # Created on the parent partitioned table — Postgres automatically
    # propagates the index to all 16 HASH partitions.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_child_nodes_acl_tags
        ON child_nodes USING GIN (acl_tags)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_child_nodes_acl_tags")
    op.execute("ALTER TABLE child_nodes DROP COLUMN IF EXISTS acl_tags")
