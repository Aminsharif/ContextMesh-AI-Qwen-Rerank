revision = "20260412_0013"
down_revision = "20260406_0012"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column("indexing_jobs", sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""))
    op.add_column("indexing_jobs", sa.Column("current_stage", sa.String(length=40), nullable=False, server_default="raw"))
    op.add_column("indexing_jobs", sa.Column("resume_from_stage", sa.String(length=40), nullable=True))
    op.add_column("indexing_jobs", sa.Column("idempotency_key", sa.String(length=120), nullable=True))
    op.add_column("indexing_jobs", sa.Column("source_checksum_sha256", sa.String(length=64), nullable=True))
    op.add_column("indexing_jobs", sa.Column("source_fingerprint", sa.String(length=64), nullable=True))
    op.add_column("indexing_jobs", sa.Column("lease_owner", sa.String(length=120), nullable=True))
    op.add_column("indexing_jobs", sa.Column("lease_expires_at", sa.DateTime(), nullable=True))
    op.add_column("indexing_jobs", sa.Column("heartbeat_at", sa.DateTime(), nullable=True))
    op.add_column("indexing_jobs", sa.Column("last_error_code", sa.String(length=80), nullable=True))
    op.add_column("indexing_jobs", sa.Column("retry_after_at", sa.DateTime(), nullable=True))
    op.create_index("ix_indexing_jobs_tenant_id", "indexing_jobs", ["tenant_id"])
    op.create_index("ix_indexing_jobs_current_stage", "indexing_jobs", ["current_stage"])
    op.create_index("ix_indexing_jobs_idempotency_key", "indexing_jobs", ["idempotency_key"])
    op.create_index("ix_indexing_jobs_source_checksum_sha256", "indexing_jobs", ["source_checksum_sha256"])
    op.create_index("ix_indexing_jobs_source_fingerprint", "indexing_jobs", ["source_fingerprint"])
    op.create_index("ix_indexing_jobs_lease_owner", "indexing_jobs", ["lease_owner"])
    op.create_index("ix_indexing_jobs_lease_expires_at", "indexing_jobs", ["lease_expires_at"])

    op.add_column("document_versions", sa.Column("metadata_schema_version", sa.String(length=100), nullable=False, server_default="v1"))
    op.add_column("document_versions", sa.Column("sparse_schema_version", sa.String(length=100), nullable=False, server_default="v1"))
    op.add_column("document_versions", sa.Column("retrieval_policy_version", sa.String(length=100), nullable=False, server_default="v1"))
    op.add_column("document_versions", sa.Column("schema_compatibility", sa.String(length=30), nullable=False, server_default="compatible"))
    op.add_column("document_versions", sa.Column("lifecycle_stage", sa.String(length=30), nullable=False, server_default="staging"))
    op.add_column("document_versions", sa.Column("ingestion_stage", sa.String(length=40), nullable=False, server_default="raw"))
    op.add_column("document_versions", sa.Column("dense_asset_ready", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("document_versions", sa.Column("sparse_asset_ready", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("document_versions", sa.Column("validation_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("document_versions", sa.Column("reindex_required", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("document_versions", sa.Column("last_failure_stage", sa.String(length=40), nullable=True))
    op.add_column("document_versions", sa.Column("last_failure_reason", sa.Text(), nullable=True))
    op.add_column("document_versions", sa.Column("storage_tier", sa.String(length=20), nullable=False, server_default="hot"))
    op.add_column("document_versions", sa.Column("soft_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("document_versions", sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("document_versions", sa.Column("validated_at", sa.DateTime(), nullable=True))
    op.add_column("document_versions", sa.Column("retired_at", sa.DateTime(), nullable=True))
    op.add_column("document_versions", sa.Column("rolled_back_at", sa.DateTime(), nullable=True))
    op.create_index("ix_document_versions_lifecycle_stage", "document_versions", ["lifecycle_stage"])
    op.create_index("ix_document_versions_ingestion_stage", "document_versions", ["ingestion_stage"])

    op.create_table(
        "ingestion_artifacts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("document_version_id", sa.String(length=36), nullable=True),
        sa.Column("indexing_job_id", sa.String(length=36), nullable=False),
        sa.Column("artifact_stage", sa.String(length=40), nullable=False),
        sa.Column("artifact_type", sa.String(length=60), nullable=False),
        sa.Column("object_uri", sa.Text(), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"]),
        sa.ForeignKeyConstraint(["indexing_job_id"], ["indexing_jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ingestion_artifacts_tenant_id", "ingestion_artifacts", ["tenant_id"])
    op.create_index("ix_ingestion_artifacts_document_id", "ingestion_artifacts", ["document_id"])
    op.create_index("ix_ingestion_artifacts_document_version_id", "ingestion_artifacts", ["document_version_id"])
    op.create_index("ix_ingestion_artifacts_indexing_job_id", "ingestion_artifacts", ["indexing_job_id"])
    op.create_index("ix_ingestion_artifacts_artifact_stage", "ingestion_artifacts", ["artifact_stage"])
    op.create_index("ix_ingestion_artifacts_artifact_type", "ingestion_artifacts", ["artifact_type"])


def downgrade() -> None:
    op.drop_index("ix_ingestion_artifacts_artifact_type", table_name="ingestion_artifacts")
    op.drop_index("ix_ingestion_artifacts_artifact_stage", table_name="ingestion_artifacts")
    op.drop_index("ix_ingestion_artifacts_indexing_job_id", table_name="ingestion_artifacts")
    op.drop_index("ix_ingestion_artifacts_document_version_id", table_name="ingestion_artifacts")
    op.drop_index("ix_ingestion_artifacts_document_id", table_name="ingestion_artifacts")
    op.drop_index("ix_ingestion_artifacts_tenant_id", table_name="ingestion_artifacts")
    op.drop_table("ingestion_artifacts")

    op.drop_index("ix_document_versions_ingestion_stage", table_name="document_versions")
    op.drop_index("ix_document_versions_lifecycle_stage", table_name="document_versions")
    op.drop_column("document_versions", "rolled_back_at")
    op.drop_column("document_versions", "retired_at")
    op.drop_column("document_versions", "validated_at")
    op.drop_column("document_versions", "legal_hold")
    op.drop_column("document_versions", "soft_deleted")
    op.drop_column("document_versions", "storage_tier")
    op.drop_column("document_versions", "last_failure_reason")
    op.drop_column("document_versions", "last_failure_stage")
    op.drop_column("document_versions", "reindex_required")
    op.drop_column("document_versions", "validation_passed")
    op.drop_column("document_versions", "sparse_asset_ready")
    op.drop_column("document_versions", "dense_asset_ready")
    op.drop_column("document_versions", "ingestion_stage")
    op.drop_column("document_versions", "lifecycle_stage")
    op.drop_column("document_versions", "schema_compatibility")
    op.drop_column("document_versions", "retrieval_policy_version")
    op.drop_column("document_versions", "sparse_schema_version")
    op.drop_column("document_versions", "metadata_schema_version")

    op.drop_index("ix_indexing_jobs_lease_expires_at", table_name="indexing_jobs")
    op.drop_index("ix_indexing_jobs_lease_owner", table_name="indexing_jobs")
    op.drop_index("ix_indexing_jobs_source_fingerprint", table_name="indexing_jobs")
    op.drop_index("ix_indexing_jobs_source_checksum_sha256", table_name="indexing_jobs")
    op.drop_index("ix_indexing_jobs_idempotency_key", table_name="indexing_jobs")
    op.drop_index("ix_indexing_jobs_current_stage", table_name="indexing_jobs")
    op.drop_index("ix_indexing_jobs_tenant_id", table_name="indexing_jobs")
    op.drop_column("indexing_jobs", "retry_after_at")
    op.drop_column("indexing_jobs", "last_error_code")
    op.drop_column("indexing_jobs", "heartbeat_at")
    op.drop_column("indexing_jobs", "lease_expires_at")
    op.drop_column("indexing_jobs", "lease_owner")
    op.drop_column("indexing_jobs", "source_fingerprint")
    op.drop_column("indexing_jobs", "source_checksum_sha256")
    op.drop_column("indexing_jobs", "idempotency_key")
    op.drop_column("indexing_jobs", "resume_from_stage")
    op.drop_column("indexing_jobs", "current_stage")
    op.drop_column("indexing_jobs", "tenant_id")
