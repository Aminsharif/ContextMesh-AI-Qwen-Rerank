revision = "20260406_0011"
down_revision = "20260406_0010"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column("documents", sa.Column("latest_version_id", sa.String(length=36), nullable=True))
    op.create_index("ix_documents_latest_version_id", "documents", ["latest_version_id"])


def downgrade() -> None:
    op.drop_index("ix_documents_latest_version_id", table_name="documents")
    op.drop_column("documents", "latest_version_id")
