revision = "20260316_0009"
down_revision = "20260305_0008"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.create_table(
        "threads",
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("interrupts", sa.JSON(), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("history", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("thread_id"),
    )
    op.create_index("ix_threads_thread_id", "threads", ["thread_id"])
    op.create_index("ix_threads_owner_id", "threads", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_threads_owner_id", table_name="threads")
    op.drop_index("ix_threads_thread_id", table_name="threads")
    op.drop_table("threads")
