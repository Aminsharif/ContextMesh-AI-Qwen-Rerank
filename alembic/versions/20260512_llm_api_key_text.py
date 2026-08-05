"""Widen llm_providers.api_key to TEXT for Fernet-encrypted keys.

Revision ID: 20260512_llm_api_key_text
Revises: 20260512_rq_cols
Create Date: 2026-05-12

The original schema stored provider API keys as VARCHAR(255), but keys are
now encrypted with Fernet before storage (see LLMProvider.set_api_key).
Fernet tokens for even moderately long keys exceed 255 characters, so the
column must be TEXT.
"""
from alembic import op
import sqlalchemy as sa


revision = "20260512_llm_api_key_text"
down_revision = "20260512_rq_cols"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("llm_providers", "api_key", type_=sa.Text(), existing_type=sa.String(length=255), existing_nullable=True)


def downgrade() -> None:
    op.alter_column("llm_providers", "api_key", type_=sa.String(length=255), existing_type=sa.Text(), existing_nullable=True)
