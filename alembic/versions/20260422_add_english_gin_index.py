"""add_english_gin_fts_index_child_nodes

Revision ID: 20260422_add_en_gin
Revises: 20260420_add_gin_fts
Create Date: 2026-04-22

Add a parallel GIN index using the 'english' config so the BM25 query's
english OR branch — added to catch stemming misses like "languages" vs
"language" — becomes indexable. Without this, the english tsvector
expression doesn't match any index and PostgreSQL falls back to a
sequential scan that routinely exceeds the 8s retrieval timeout.

The expression must exactly mirror what the query in
app.agent.retrieval.PgFtsKeywordRetriever._search puts into its WHERE:

    to_tsvector('english', COALESCE(keyword_text, '') || ' ' || COALESCE(title, ''))
"""
from alembic import op


revision = "20260422_add_en_gin"
down_revision = "20260420_add_gin_fts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_child_nodes_fts_english_keyword_title
        ON child_nodes
        USING gin (
            to_tsvector('english', COALESCE(keyword_text, '') || ' ' || COALESCE(title, ''))
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_child_nodes_fts_english_keyword_title")
