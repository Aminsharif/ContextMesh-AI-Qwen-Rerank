from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String

from app.core.database import Base


class RetrievalStageMetric(Base):
    __tablename__ = "retrieval_stage_metrics"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    retrieval_log_id = Column(String(36), ForeignKey("retrieval_logs.id"), nullable=False, index=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    stage_name = Column(String(64), nullable=False, index=True)
    latency_ms = Column(Integer, nullable=False, default=0)
    outcome = Column(String(40), nullable=False, default="unknown")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
