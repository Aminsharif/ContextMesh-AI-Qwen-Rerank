from datetime import datetime

from sqlalchemy import Column, DateTime, JSON, String, Text

from app.core.database import Base


class Thread(Base):
    __tablename__ = "threads"

    thread_id = Column(String(64), primary_key=True, index=True)
    owner_id = Column(String(36), nullable=True, index=True)
    metadata_json = Column("metadata", JSON, nullable=False, default=dict)
    status = Column(String(20), nullable=False, default="idle")
    latest_run_id = Column(String(64), nullable=True, index=True)
    latest_checkpoint_id = Column(String(128), nullable=True, index=True)
    state_manifest_uri = Column(Text, nullable=True)
    state_updated_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
