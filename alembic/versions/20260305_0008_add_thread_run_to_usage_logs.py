revision = "20260305_0008"
down_revision = "20260303_0007"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column("usage_logs", sa.Column("thread_id", sa.String(length=36), nullable=True))
    op.add_column("usage_logs", sa.Column("run_id", sa.String(length=36), nullable=True))
    op.create_index("ix_usage_logs_thread_id", "usage_logs", ["thread_id"])
    op.create_index("ix_usage_logs_run_id", "usage_logs", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_usage_logs_run_id", table_name="usage_logs")
    op.drop_index("ix_usage_logs_thread_id", table_name="usage_logs")
    op.drop_column("usage_logs", "run_id")
    op.drop_column("usage_logs", "thread_id")
