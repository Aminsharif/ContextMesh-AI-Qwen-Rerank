revision = "20260415_0014"
down_revision = "20260412_0013"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    with op.batch_alter_table("threads") as batch_op:
        batch_op.add_column(sa.Column("latest_run_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("latest_checkpoint_id", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("state_manifest_uri", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("state_updated_at", sa.DateTime(), nullable=True))
        batch_op.create_index("ix_threads_latest_run_id", ["latest_run_id"], unique=False)
        batch_op.create_index("ix_threads_latest_checkpoint_id", ["latest_checkpoint_id"], unique=False)
        batch_op.drop_column("interrupts")
        batch_op.drop_column("values")
        batch_op.drop_column("history")

    with op.batch_alter_table("retrieval_logs") as batch_op:
        batch_op.add_column(
            sa.Column(
                "request_flags",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch_op.drop_column("request_metadata")
    op.create_index(
        "ix_retrieval_logs_tenant_created_at",
        "retrieval_logs",
        ["tenant_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_retrieval_logs_tenant_thread_created_at",
        "retrieval_logs",
        ["tenant_id", "thread_id", "created_at"],
        unique=False,
    )

    with op.batch_alter_table("retrieval_log_hits") as batch_op:
        batch_op.add_column(sa.Column("content_uri", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("metadata_digest", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_retrieval_log_hits_metadata_digest", ["metadata_digest"], unique=False)
        batch_op.drop_column("metadata_json")
    op.create_index(
        "ix_retrieval_log_hits_tenant_created_stage",
        "retrieval_log_hits",
        ["tenant_id", "created_at", "hit_stage"],
        unique=False,
    )

    with op.batch_alter_table("ingestion_artifacts") as batch_op:
        batch_op.add_column(sa.Column("manifest_format", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("payload_bytes", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ingestion_artifacts") as batch_op:
        batch_op.drop_column("payload_bytes")
        batch_op.drop_column("manifest_format")

    op.drop_index("ix_retrieval_log_hits_tenant_created_stage", table_name="retrieval_log_hits")
    with op.batch_alter_table("retrieval_log_hits") as batch_op:
        batch_op.add_column(
            sa.Column(
                "metadata_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch_op.drop_index("ix_retrieval_log_hits_metadata_digest")
        batch_op.drop_column("metadata_digest")
        batch_op.drop_column("content_uri")

    op.drop_index("ix_retrieval_logs_tenant_thread_created_at", table_name="retrieval_logs")
    op.drop_index("ix_retrieval_logs_tenant_created_at", table_name="retrieval_logs")
    with op.batch_alter_table("retrieval_logs") as batch_op:
        batch_op.add_column(
            sa.Column(
                "request_metadata",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch_op.drop_column("request_flags")

    with op.batch_alter_table("threads") as batch_op:
        batch_op.add_column(
            sa.Column(
                "history",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch_op.add_column(
            sa.Column(
                "values",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch_op.add_column(
            sa.Column(
                "interrupts",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch_op.drop_index("ix_threads_latest_checkpoint_id")
        batch_op.drop_index("ix_threads_latest_run_id")
        batch_op.drop_column("state_updated_at")
        batch_op.drop_column("state_manifest_uri")
        batch_op.drop_column("latest_checkpoint_id")
        batch_op.drop_column("latest_run_id")
