revision = "20260225_0002"
down_revision = "20260224_0001"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column("documents", sa.Column("source_url", sa.String(length=512), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "source_url")
