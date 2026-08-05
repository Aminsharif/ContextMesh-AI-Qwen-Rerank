from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String

from app.core.database import Base


class DocumentAcl(Base):
    __tablename__ = "document_acl"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    principal_type = Column(String(30), nullable=False, index=True)
    principal_id = Column(String(255), nullable=False, index=True)
    access_level = Column(String(30), nullable=False, default="read")
    effect = Column(String(20), nullable=False, default="allow")
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
