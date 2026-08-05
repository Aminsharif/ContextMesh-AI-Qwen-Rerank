"""Add content_fingerprint to parent_nodes for section-level delta re-indexing.

Revision ID: 20260512_add_parent_fingerprint
Revises: 20260512_add_acl_tags_column
Create Date: 2026-05-12

Previously, re-indexing a document that changed in only one section would
re-embed ALL parent chunks because fingerprinting was only at the document
level. This migration adds a per-parent content_fingerprint so the worker
can identify unchanged sections and clone their embedding vectors instead
of calling the embedding API, saving compute proportional to the fraction
of the document that stayed the same.

Fingerprint formula: sha256(PIPELINE_VERSION + "::" + parent_text)
Same salt strategy as _document_checksums() in worker/indexing.py — bumping
_PIPELINE_VERSION invalidates all parent fingerprints and forces a full
re-embed on the next index run.
"""
from alembic import op


revision = "20260512_add_parent_fingerprint"
down_revision = "20260512_add_acl_tags_column"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE parent_nodes ADD COLUMN IF NOT EXISTS content_fingerprint TEXT"
    )
    # B-tree index so the delta query (WHERE content_fingerprint = ?)
    # can skip irrelevant rows quickly.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_parent_nodes_content_fingerprint
        ON parent_nodes (content_fingerprint, document_id)
        WHERE content_fingerprint IS NOT NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_parent_nodes_content_fingerprint")
    op.execute("ALTER TABLE parent_nodes DROP COLUMN IF EXISTS content_fingerprint")
