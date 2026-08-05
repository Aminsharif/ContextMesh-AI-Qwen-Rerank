from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base


class DeadLetterJob(Base):
    """Terminal record for a queue job that exceeded its retry budget.

    Written by `app.worker.failure_handler.record_dead_letter` (registered
    as RQ's `on_failure` callback). Ops alerting reads from this table —
    the worker side only inserts rows and never reads them, so a failed
    write here must NOT propagate (would lose the failure entirely).
    """

    __tablename__ = "dead_letter_jobs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    rq_job_id = Column(String(120), nullable=False, index=True)
    fn_name = Column(String(255), nullable=False, index=True)
    queue_name = Column(String(120), nullable=True, index=True)
    document_id = Column(String(36), nullable=True, index=True)
    indexing_job_id = Column(String(36), nullable=True, index=True)
    tenant_id = Column(String(36), nullable=True, index=True)
    args_json = Column(JSONB, nullable=True)
    kwargs_json = Column(JSONB, nullable=True)
    error_class = Column(String(255), nullable=True)
    error_message = Column(Text, nullable=True)
    traceback_text = Column(Text, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    failed_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
