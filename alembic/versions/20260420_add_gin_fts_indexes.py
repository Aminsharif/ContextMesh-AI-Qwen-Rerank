"""add_gin_fts_index_child_nodes

Revision ID: 20260420_add_gin_fts
Revises: 
Create Date: 2026-04-20

Add GIN full-text search index on child_nodes (keyword_text + title)
and parent_nodes (summary_text + section_path) to prevent BM25 timeouts.
"""
from alembic import op


revision = "20260420_add_gin_fts"
down_revision = "4b986f27244c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # GIN FTS index on child_nodes for keyword_text + title combination
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_child_nodes_fts_keyword_title
        ON child_nodes
        USING gin (
            to_tsvector('simple', COALESCE(keyword_text, '') || ' ' || COALESCE(title, ''))
        )
        """
    )

    # GIN FTS index on parent_nodes for summary_text + section_path combination
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_parent_nodes_fts_summary_section
        ON parent_nodes
        USING gin (
            to_tsvector('simple', COALESCE(summary_text, '') || ' ' || COALESCE(section_path, ''))
        )
        """
    )

    # Index on child_nodes.tenant_id for faster tenant filtering
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_child_nodes_tenant_id
        ON child_nodes (tenant_id)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_child_nodes_fts_keyword_title")
    op.execute("DROP INDEX IF EXISTS idx_parent_nodes_fts_summary_section")
    op.execute("DROP INDEX IF EXISTS idx_child_nodes_tenant_id")
