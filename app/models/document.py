from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from app.core.database import Base


class Document(Base):
    __tablename__ = "documents"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    file_name = Column(String(255), nullable=False)
    file_type = Column(String(50), nullable=False)
    file_size = Column(Integer, nullable=False)
    source_url = Column(String(512), nullable=True)
    status = Column(String(20), nullable=False, default="queued")
    progress_percent = Column(Integer, nullable=False, default=0)
    chunk_count = Column(Integer, nullable=True)
    # ON DELETE SET NULL: when a version is hard-deleted out-of-band
    # (admin tooling, retention sweep), nulling the pointer is correct —
    # the document still exists, it just has no "current" version. The
    # opposite (RESTRICT) would block legitimate version deletes.
    latest_version_id = Column(
        String(36),
        ForeignKey("document_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
