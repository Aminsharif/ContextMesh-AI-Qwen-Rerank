revision = "20260406_0012"
down_revision = "20260406_0011"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.create_table(
        "document_acl",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("principal_type", sa.String(length=30), nullable=False),
        sa.Column("principal_id", sa.String(length=255), nullable=False),
        sa.Column("access_level", sa.String(length=30), nullable=False, server_default="read"),
        sa.Column("effect", sa.String(length=20), nullable=False, server_default="allow"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_document_acl_tenant_id", "document_acl", ["tenant_id"])
    op.create_index("ix_document_acl_document_id", "document_acl", ["document_id"])
    op.create_index("ix_document_acl_principal_type", "document_acl", ["principal_type"])
    op.create_index("ix_document_acl_principal_id", "document_acl", ["principal_id"])
    op.create_index("ix_document_acl_is_active", "document_acl", ["is_active"])

    op.create_table(
        "retrieval_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("rewritten_query_text", sa.Text(), nullable=True),
        sa.Column("selected_document_ids", sa.JSON(), nullable=False),
        sa.Column("request_metadata", sa.JSON(), nullable=False),
        sa.Column("vector_hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("bm25_hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("parent_hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retrieved_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retrieval_latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_retrieval_logs_tenant_id", "retrieval_logs", ["tenant_id"])
    op.create_index("ix_retrieval_logs_user_id", "retrieval_logs", ["user_id"])
    op.create_index("ix_retrieval_logs_thread_id", "retrieval_logs", ["thread_id"])
    op.create_index("ix_retrieval_logs_run_id", "retrieval_logs", ["run_id"])

    op.create_table(
        "retrieval_log_hits",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("retrieval_log_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("hit_stage", sa.String(length=50), nullable=False),
        sa.Column("rank_position", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=True),
        sa.Column("document_version_id", sa.String(length=36), nullable=True),
        sa.Column("parent_id", sa.String(length=64), nullable=True),
        sa.Column("child_id", sa.String(length=64), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["retrieval_log_id"], ["retrieval_logs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_retrieval_log_hits_retrieval_log_id", "retrieval_log_hits", ["retrieval_log_id"])
    op.create_index("ix_retrieval_log_hits_tenant_id", "retrieval_log_hits", ["tenant_id"])
    op.create_index("ix_retrieval_log_hits_hit_stage", "retrieval_log_hits", ["hit_stage"])
    op.create_index("ix_retrieval_log_hits_document_id", "retrieval_log_hits", ["document_id"])
    op.create_index("ix_retrieval_log_hits_document_version_id", "retrieval_log_hits", ["document_version_id"])
    op.create_index("ix_retrieval_log_hits_parent_id", "retrieval_log_hits", ["parent_id"])
    op.create_index("ix_retrieval_log_hits_child_id", "retrieval_log_hits", ["child_id"])


def downgrade() -> None:
    op.drop_index("ix_retrieval_log_hits_child_id", table_name="retrieval_log_hits")
    op.drop_index("ix_retrieval_log_hits_parent_id", table_name="retrieval_log_hits")
    op.drop_index("ix_retrieval_log_hits_document_version_id", table_name="retrieval_log_hits")
    op.drop_index("ix_retrieval_log_hits_document_id", table_name="retrieval_log_hits")
    op.drop_index("ix_retrieval_log_hits_hit_stage", table_name="retrieval_log_hits")
    op.drop_index("ix_retrieval_log_hits_tenant_id", table_name="retrieval_log_hits")
    op.drop_index("ix_retrieval_log_hits_retrieval_log_id", table_name="retrieval_log_hits")
    op.drop_table("retrieval_log_hits")

    op.drop_index("ix_retrieval_logs_run_id", table_name="retrieval_logs")
    op.drop_index("ix_retrieval_logs_thread_id", table_name="retrieval_logs")
    op.drop_index("ix_retrieval_logs_user_id", table_name="retrieval_logs")
    op.drop_index("ix_retrieval_logs_tenant_id", table_name="retrieval_logs")
    op.drop_table("retrieval_logs")

    op.drop_index("ix_document_acl_is_active", table_name="document_acl")
    op.drop_index("ix_document_acl_principal_id", table_name="document_acl")
    op.drop_index("ix_document_acl_principal_type", table_name="document_acl")
    op.drop_index("ix_document_acl_document_id", table_name="document_acl")
    op.drop_index("ix_document_acl_tenant_id", table_name="document_acl")
    op.drop_table("document_acl")
