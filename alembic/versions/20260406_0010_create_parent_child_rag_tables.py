revision = "20260406_0010"
down_revision = "20260316_0009"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.create_table(
        "document_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("source_version_ref", sa.String(length=255), nullable=True),
        sa.Column("version_label", sa.String(length=100), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("promotion_status", sa.String(length=30), nullable=False, server_default="staging"),
        sa.Column("ingestion_job_id", sa.String(length=36), nullable=True),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("content_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("raw_object_uri", sa.Text(), nullable=False),
        sa.Column("normalized_object_uri", sa.Text(), nullable=True),
        sa.Column("extracted_text_object_uri", sa.Text(), nullable=True),
        sa.Column("embedding_model_name", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("embedding_version", sa.String(length=100), nullable=False, server_default="default"),
        sa.Column("parser_version", sa.String(length=100), nullable=False, server_default="v1"),
        sa.Column("parent_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("child_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("promoted_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["ingestion_job_id"], ["indexing_jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "version_no", name="uq_document_versions_document_version_no"),
    )
    op.create_index("ix_document_versions_document_id", "document_versions", ["document_id"])
    op.create_index("ix_document_versions_tenant_id", "document_versions", ["tenant_id"])
    op.create_index("ix_document_versions_ingestion_job_id", "document_versions", ["ingestion_job_id"])
    op.create_index("ix_document_versions_checksum_sha256", "document_versions", ["checksum_sha256"])
    op.create_index("ix_document_versions_content_fingerprint", "document_versions", ["content_fingerprint"])

    op.create_table(
        "parent_nodes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("parent_id", sa.String(length=64), nullable=False),
        sa.Column("document_version_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("parent_index", sa.Integer(), nullable=False),
        sa.Column("parent_type", sa.String(length=50), nullable=False, server_default="section"),
        sa.Column("title", sa.String(length=1000), nullable=True),
        sa.Column("section_path", sa.Text(), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary_text", sa.Text(), nullable=True),
        sa.Column("keyword_text", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_version_id", "parent_index", name="uq_parent_nodes_version_parent_index"),
    )
    op.create_index("ix_parent_nodes_parent_id", "parent_nodes", ["parent_id"], unique=True)
    op.create_index("ix_parent_nodes_document_version_id", "parent_nodes", ["document_version_id"])
    op.create_index("ix_parent_nodes_document_id", "parent_nodes", ["document_id"])
    op.create_index("ix_parent_nodes_tenant_id", "parent_nodes", ["tenant_id"])
    op.create_index("ix_parent_nodes_is_active", "parent_nodes", ["is_active"])

    op.create_table(
        "child_nodes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("child_id", sa.String(length=64), nullable=False),
        sa.Column("parent_id", sa.String(length=64), nullable=False),
        sa.Column("document_version_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("child_index_within_parent", sa.Integer(), nullable=False),
        sa.Column("global_child_index", sa.Integer(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("section_path", sa.Text(), nullable=True),
        sa.Column("title", sa.String(length=1000), nullable=True),
        sa.Column("keyword_text", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("parent_id", "child_index_within_parent", name="uq_child_nodes_parent_child_index"),
        sa.UniqueConstraint("document_version_id", "global_child_index", name="uq_child_nodes_version_global_index"),
    )
    op.create_index("ix_child_nodes_child_id", "child_nodes", ["child_id"], unique=True)
    op.create_index("ix_child_nodes_parent_id", "child_nodes", ["parent_id"])
    op.create_index("ix_child_nodes_document_version_id", "child_nodes", ["document_version_id"])
    op.create_index("ix_child_nodes_document_id", "child_nodes", ["document_id"])
    op.create_index("ix_child_nodes_tenant_id", "child_nodes", ["tenant_id"])
    op.create_index("ix_child_nodes_is_active", "child_nodes", ["is_active"])

    op.create_table(
        "resolved_acl_snapshots",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("document_version_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("acl_hash", sa.String(length=64), nullable=False),
        sa.Column("acl_tags", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_version_id", name="uq_acl_snapshot_document_version"),
    )
    op.create_index("ix_resolved_acl_snapshots_tenant_id", "resolved_acl_snapshots", ["tenant_id"])
    op.create_index("ix_resolved_acl_snapshots_document_version_id", "resolved_acl_snapshots", ["document_version_id"])
    op.create_index("ix_resolved_acl_snapshots_document_id", "resolved_acl_snapshots", ["document_id"])
    op.create_index("ix_resolved_acl_snapshots_acl_hash", "resolved_acl_snapshots", ["acl_hash"])

    op.create_table(
        "index_promotions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("document_version_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("from_vector_namespace", sa.String(length=255), nullable=True),
        sa.Column("to_vector_namespace", sa.String(length=255), nullable=False),
        sa.Column("promotion_status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("promotion_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_index_promotions_tenant_id", "index_promotions", ["tenant_id"])
    op.create_index("ix_index_promotions_document_version_id", "index_promotions", ["document_version_id"])
    op.create_index("ix_index_promotions_document_id", "index_promotions", ["document_id"])
    op.create_index("ix_index_promotions_promotion_status", "index_promotions", ["promotion_status"])


def downgrade() -> None:
    op.drop_index("ix_index_promotions_promotion_status", table_name="index_promotions")
    op.drop_index("ix_index_promotions_document_id", table_name="index_promotions")
    op.drop_index("ix_index_promotions_document_version_id", table_name="index_promotions")
    op.drop_index("ix_index_promotions_tenant_id", table_name="index_promotions")
    op.drop_table("index_promotions")

    op.drop_index("ix_resolved_acl_snapshots_acl_hash", table_name="resolved_acl_snapshots")
    op.drop_index("ix_resolved_acl_snapshots_document_id", table_name="resolved_acl_snapshots")
    op.drop_index("ix_resolved_acl_snapshots_document_version_id", table_name="resolved_acl_snapshots")
    op.drop_index("ix_resolved_acl_snapshots_tenant_id", table_name="resolved_acl_snapshots")
    op.drop_table("resolved_acl_snapshots")

    op.drop_index("ix_child_nodes_is_active", table_name="child_nodes")
    op.drop_index("ix_child_nodes_tenant_id", table_name="child_nodes")
    op.drop_index("ix_child_nodes_document_id", table_name="child_nodes")
    op.drop_index("ix_child_nodes_document_version_id", table_name="child_nodes")
    op.drop_index("ix_child_nodes_parent_id", table_name="child_nodes")
    op.drop_index("ix_child_nodes_child_id", table_name="child_nodes")
    op.drop_table("child_nodes")

    op.drop_index("ix_parent_nodes_is_active", table_name="parent_nodes")
    op.drop_index("ix_parent_nodes_tenant_id", table_name="parent_nodes")
    op.drop_index("ix_parent_nodes_document_id", table_name="parent_nodes")
    op.drop_index("ix_parent_nodes_document_version_id", table_name="parent_nodes")
    op.drop_index("ix_parent_nodes_parent_id", table_name="parent_nodes")
    op.drop_table("parent_nodes")

    op.drop_index("ix_document_versions_content_fingerprint", table_name="document_versions")
    op.drop_index("ix_document_versions_checksum_sha256", table_name="document_versions")
    op.drop_index("ix_document_versions_ingestion_job_id", table_name="document_versions")
    op.drop_index("ix_document_versions_tenant_id", table_name="document_versions")
    op.drop_index("ix_document_versions_document_id", table_name="document_versions")
    op.drop_table("document_versions")
