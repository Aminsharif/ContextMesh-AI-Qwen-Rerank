from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, String, Text

from app.core.database import Base


class IndexPromotion(Base):
    __tablename__ = "index_promotions"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    document_version_id = Column(String(36), ForeignKey("document_versions.id"), nullable=False, index=True)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    from_vector_namespace = Column(String(255), nullable=True)
    to_vector_namespace = Column(String(255), nullable=False)
    promotion_status = Column(String(30), nullable=False, default="pending", index=True)
    promotion_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)
