from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, JSON, String

from app.core.database import Base


class ThreadStateManifest(Base):
    __tablename__ = "thread_state_manifests"

    thread_id = Column(String(64), ForeignKey("threads.thread_id"), primary_key=True, index=True)
    manifest_uri = Column(String(255), nullable=False, unique=True, index=True)
    payload_json = Column(JSON, nullable=False, default=dict)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        onupdate=lambda: datetime.now(timezone.utc),
    )
    expires_at = Column(DateTime, nullable=True, index=True)
