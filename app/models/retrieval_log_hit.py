from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, Float, ForeignKey, Index, Integer, String, Text

from app.core.database import Base


class RetrievalLogHit(Base):
    __tablename__ = "retrieval_log_hits"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    # L7: cascade delete with the parent retrieval_log row. A hit row is a
    # detail child of the log; orphans would inflate hit counts on
    # tenant-export queries and serve no debug value.
    retrieval_log_id = Column(
        String(36),
        ForeignKey("retrieval_logs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id = Column(String(36), nullable=False, index=True)
    hit_stage = Column(String(50), nullable=False, index=True)
    rank_position = Column(Integer, nullable=False)
    document_id = Column(String(36), nullable=True, index=True)
    document_version_id = Column(String(36), nullable=True, index=True)
    parent_id = Column(String(64), nullable=True, index=True)
    child_id = Column(String(64), nullable=True, index=True)
    score = Column(Float, nullable=True)
    lexical_score = Column(Float, nullable=True)
    vector_score = Column(Float, nullable=True)
    score_explanation = Column(Text, nullable=True)
    content_uri = Column(Text, nullable=True)
    metadata_digest = Column(String(64), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_retrieval_log_hits_tenant_created_stage", "tenant_id", "created_at", "hit_stage"),
    )
