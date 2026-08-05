from datetime import datetime
from uuid import uuid4

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base


class IndexingJob(Base):
    __tablename__ = "indexing_jobs"
    # CHECK guards against the empty-string footgun: an empty tenant_id
    # silently passes nullable=False but breaks every tenant-scoped
    # query. Default removed alongside the constraint so callers must
    # set it explicitly.
    __table_args__ = (
        CheckConstraint("tenant_id <> ''", name="ck_indexing_jobs_tenant_id_nonempty"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    job_type = Column(String(20), nullable=False, default="index")
    priority = Column(Integer, nullable=False, default=3)
    status = Column(String(20), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    current_stage = Column(String(40), nullable=False, default="raw", index=True)
    resume_from_stage = Column(String(40), nullable=True)
    idempotency_key = Column(String(120), nullable=True, index=True)
    # M11: per-stage idempotency. JSON keyed by stage name with
    #   { "completed_at": iso8601, "fingerprint": <source_fingerprint at time of completion> }
    # On retry the worker compares each stage's recorded fingerprint to the
    # current source fingerprint; matching fingerprint -> skip the stage.
    # If `source_fingerprint` changes between retries (e.g. user re-uploaded
    # the file), the recorded entries are intentionally invalidated.
    stage_completion_states = Column(JSONB, nullable=True)
    source_checksum_sha256 = Column(String(64), nullable=True, index=True)
    source_fingerprint = Column(String(64), nullable=True, index=True)
    lease_owner = Column(String(120), nullable=True, index=True)
    lease_expires_at = Column(DateTime, nullable=True, index=True)
    heartbeat_at = Column(DateTime, nullable=True)
    last_error_code = Column(String(80), nullable=True)
    retry_after_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
