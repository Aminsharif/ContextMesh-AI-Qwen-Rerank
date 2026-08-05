revision = "20260415_0017"
down_revision = "20260415_0016"
branch_labels = None
depends_on = None

from alembic import op
from alembic import context
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column(
        "retrieval_logs",
        sa.Column("degraded_mode", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_retrieval_logs_degraded_mode", "retrieval_logs", ["degraded_mode"], unique=False)
    op.create_table(
        "retrieval_stage_metrics",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("retrieval_log_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("stage_name", sa.String(length=64), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("outcome", sa.String(length=40), nullable=False, server_default=sa.text("'unknown'")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["retrieval_log_id"], ["retrieval_logs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_retrieval_stage_metrics_retrieval_log_id", "retrieval_stage_metrics", ["retrieval_log_id"], unique=False)
    op.create_index("ix_retrieval_stage_metrics_tenant_id", "retrieval_stage_metrics", ["tenant_id"], unique=False)
    op.create_index("ix_retrieval_stage_metrics_stage_name", "retrieval_stage_metrics", ["stage_name"], unique=False)
    dialect_name = context.get_context().dialect.name
    if dialect_name == "postgresql":
        op.execute(
            """
            UPDATE retrieval_logs
            SET degraded_mode =
                CASE
                    WHEN COALESCE(request_flags->>'degraded_mode', '') IN ('1', 'true', 'True') THEN TRUE
                    ELSE FALSE
                END
            """
        )
    else:
        op.execute(
            """
            UPDATE retrieval_logs
            SET degraded_mode =
                CASE
                    WHEN json_extract(request_flags, '$.degraded_mode') IN (1, '1', 'true', 'True') THEN 1
                    ELSE 0
                END
            """
        )


def downgrade() -> None:
    op.drop_index("ix_retrieval_stage_metrics_stage_name", table_name="retrieval_stage_metrics")
    op.drop_index("ix_retrieval_stage_metrics_tenant_id", table_name="retrieval_stage_metrics")
    op.drop_index("ix_retrieval_stage_metrics_retrieval_log_id", table_name="retrieval_stage_metrics")
    op.drop_table("retrieval_stage_metrics")
    op.drop_index("ix_retrieval_logs_degraded_mode", table_name="retrieval_logs")
    op.drop_column("retrieval_logs", "degraded_mode")
