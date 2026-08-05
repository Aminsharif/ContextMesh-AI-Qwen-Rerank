"""Expand profile_image column type.

Revision ID: 20260225_0005
Revises: 20260225_0004
Create Date: 2026-02-25 00:05:00.000000
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20260225_0005"
down_revision = "20260225_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "profile_image",
            existing_type=sa.String(length=500),
            type_=sa.Text(),
            existing_nullable=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "profile_image",
            existing_type=sa.Text(),
            type_=sa.String(length=500),
            existing_nullable=True,
        )
