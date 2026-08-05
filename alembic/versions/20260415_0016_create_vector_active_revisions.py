revision = "20260415_0016"
down_revision = "20260415_0015"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.create_table(
        "vector_active_revisions",
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("dense_revision", sa.String(length=255), nullable=True),
        sa.Column("sparse_revision", sa.String(length=255), nullable=True),
        sa.Column("backend_provider", sa.String(length=64), nullable=False, server_default=sa.text("'unknown'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_index(
        "ix_vector_active_revisions_backend_provider",
        "vector_active_revisions",
        ["backend_provider"],
        unique=False,
    )
    op.create_index(
        "ix_vector_active_revisions_updated_at",
        "vector_active_revisions",
        ["updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_vector_active_revisions_updated_at", table_name="vector_active_revisions")
    op.drop_index("ix_vector_active_revisions_backend_provider", table_name="vector_active_revisions")
    op.drop_table("vector_active_revisions")
