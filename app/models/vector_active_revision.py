from datetime import datetime

from sqlalchemy import Column, DateTime, String
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base


class VectorActiveRevision(Base):
    __tablename__ = "vector_active_revisions"

    tenant_id = Column(String(36), primary_key=True)
    dense_revision = Column(String(255), nullable=True)
    sparse_revision = Column(String(255), nullable=True)
    backend_provider = Column(String(64), nullable=False, default="unknown")
    metadata_json = Column(JSONB, nullable=False, default=dict)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False, onupdate=datetime.utcnow)
