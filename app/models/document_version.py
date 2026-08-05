from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_no", name="uq_document_versions_document_version_no"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    source_version_ref = Column(String(255), nullable=True)
    version_label = Column(String(100), nullable=True)
    is_active = Column(Boolean, nullable=False, default=False)
    promotion_status = Column(String(30), nullable=False, default="staging")
    ingestion_job_id = Column(String(36), ForeignKey("indexing_jobs.id"), nullable=True, index=True)
    checksum_sha256 = Column(String(64), nullable=False, index=True)
    content_fingerprint = Column(String(64), nullable=False, index=True)
    raw_object_uri = Column(Text, nullable=False)
    normalized_object_uri = Column(Text, nullable=True)
    extracted_text_object_uri = Column(Text, nullable=True)
    embedding_model_name = Column(String(255), nullable=False, default="")
    embedding_version = Column(String(100), nullable=False, default="default")
    parser_version = Column(String(100), nullable=False, default="v1")
    metadata_schema_version = Column(String(100), nullable=False, default="v1")
    sparse_schema_version = Column(String(100), nullable=False, default="v1")
    retrieval_policy_version = Column(String(100), nullable=False, default="v1")
    schema_compatibility = Column(String(30), nullable=False, default="compatible")
    lifecycle_stage = Column(String(30), nullable=False, default="staging", index=True)
    ingestion_stage = Column(String(40), nullable=False, default="raw", index=True)
    dense_asset_ready = Column(Boolean, nullable=False, default=False)
    sparse_asset_ready = Column(Boolean, nullable=False, default=False)
    validation_passed = Column(Boolean, nullable=False, default=False)
    reindex_required = Column(Boolean, nullable=False, default=False)
    last_failure_stage = Column(String(40), nullable=True)
    last_failure_reason = Column(Text, nullable=True)
    storage_tier = Column(String(20), nullable=False, default="hot")
    soft_deleted = Column(Boolean, nullable=False, default=False)
    legal_hold = Column(Boolean, nullable=False, default=False)
    parent_count = Column(Integer, nullable=False, default=0)
    child_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    promoted_at = Column(DateTime, nullable=True)
    validated_at = Column(DateTime, nullable=True)
    retired_at = Column(DateTime, nullable=True)
    rolled_back_at = Column(DateTime, nullable=True)
