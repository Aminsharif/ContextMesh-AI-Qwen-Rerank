from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, JSON, String, UniqueConstraint

from app.core.database import Base


class ResolvedAclSnapshot(Base):
    __tablename__ = "resolved_acl_snapshots"
    __table_args__ = (
        UniqueConstraint("document_version_id", name="uq_acl_snapshot_document_version"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    # L7: ON DELETE CASCADE on both FKs. A snapshot is meaningless once
    # the document/version it references is gone — leaving orphan rows
    # would let an old ACL hash live on and trip the next reconcile.
    document_version_id = Column(
        String(36),
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id = Column(
        String(36),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    acl_hash = Column(String(64), nullable=False, index=True)
    acl_tags = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
