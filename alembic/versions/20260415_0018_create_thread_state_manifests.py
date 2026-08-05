revision = "20260415_0018"
down_revision = "20260415_0017"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.create_table(
        "thread_state_manifests",
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("manifest_uri", sa.String(length=255), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["thread_id"], ["threads.thread_id"]),
        sa.PrimaryKeyConstraint("thread_id"),
    )
    op.create_index("ix_thread_state_manifests_thread_id", "thread_state_manifests", ["thread_id"], unique=False)
    op.create_index("ix_thread_state_manifests_manifest_uri", "thread_state_manifests", ["manifest_uri"], unique=True)
    op.create_index("ix_thread_state_manifests_expires_at", "thread_state_manifests", ["expires_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_thread_state_manifests_expires_at", table_name="thread_state_manifests")
    op.drop_index("ix_thread_state_manifests_manifest_uri", table_name="thread_state_manifests")
    op.drop_index("ix_thread_state_manifests_thread_id", table_name="thread_state_manifests")
    op.drop_table("thread_state_manifests")
