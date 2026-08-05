from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base


class IngestionArtifact(Base):
    __tablename__ = "ingestion_artifacts"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id = Column(String(36), ForeignKey("document_versions.id"), nullable=True, index=True)
    indexing_job_id = Column(String(36), ForeignKey("indexing_jobs.id"), nullable=False, index=True)
    artifact_stage = Column(String(40), nullable=False, index=True)
    artifact_type = Column(String(60), nullable=False, index=True)
    object_uri = Column(Text, nullable=False)
    manifest_format = Column(String(40), nullable=True)
    payload_bytes = Column(Integer, nullable=True)
    checksum_sha256 = Column(String(64), nullable=True)
    metadata_json = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
