revision = "20260225_0004"
down_revision = "20260225_0003"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("profile_image", sa.String(length=500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "profile_image")
