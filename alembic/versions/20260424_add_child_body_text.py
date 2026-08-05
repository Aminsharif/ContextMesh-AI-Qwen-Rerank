"""add body_text column to child_nodes

Revision ID: 20260424_add_body_text
Revises: 20260422_add_en_gin
Create Date: 2026-04-24

`child_nodes.keyword_text` is a BM25-optimized blob — it prepends
file_name, section_path, category, source_type, and truncates the body
to 700 chars. That shape is great for FTS recall but terrible input for a
cross-encoder reranker: the UUID/category noise in the first few tokens
drags the relevance score to ~0 for every candidate, which in turn trips
the confidence_floor refusal in generate_answer.

This column stores the raw child-chunk body text (same thing that goes
into langchain_pg_embedding.document) so the BM25 retriever can return
real chunk text for rerank/generation. Nullable because existing rows
need to be backfilled separately; the BM25 retriever falls back to
keyword_text if body_text is NULL so the system keeps working during
rollout.
"""
from alembic import op
import sqlalchemy as sa


revision = "20260424_add_body_text"
down_revision = "20260422_add_en_gin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "child_nodes",
        sa.Column("body_text", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("child_nodes", "body_text")
