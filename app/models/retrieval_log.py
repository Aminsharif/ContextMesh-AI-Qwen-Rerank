from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, Index, Integer, JSON, String, Text

from app.core.database import Base


class RetrievalLog(Base):
    __tablename__ = "retrieval_logs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    user_id = Column(String(36), nullable=False, index=True)
    thread_id = Column(String(64), nullable=True, index=True)
    run_id = Column(String(64), nullable=True, index=True)
    query_text = Column(Text, nullable=False)
    rewritten_query_text = Column(Text, nullable=True)
    selected_document_ids = Column(JSON, nullable=False, default=list)
    request_flags = Column(JSON, nullable=False, default=dict)
    vector_hit_count = Column(Integer, nullable=False, default=0)
    bm25_hit_count = Column(Integer, nullable=False, default=0)
    parent_hit_count = Column(Integer, nullable=False, default=0)
    retrieved_count = Column(Integer, nullable=False, default=0)
    retrieval_latency_ms = Column(Integer, nullable=False, default=0)
    degraded_mode = Column(Boolean, nullable=False, default=False, index=True)
    # Quality metric columns — added by alembic 20260512_rq_cols.
    # Promoted from request_flags JSON so aggregate queries don't need JSON scanning.
    retrieval_mode = Column(String(32), nullable=True, index=True)
    rerank_latency_ms = Column(Integer, nullable=True)
    reranked_count = Column(Integer, nullable=True)
    chunks_above_threshold = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_retrieval_logs_tenant_created_at", "tenant_id", "created_at"),
        Index("ix_retrieval_logs_tenant_thread_created_at", "tenant_id", "thread_id", "created_at"),
    )
