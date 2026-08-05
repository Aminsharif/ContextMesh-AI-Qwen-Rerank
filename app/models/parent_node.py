from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base


class ParentNode(Base):
    __tablename__ = "parent_nodes"
    # `parent_id` UNIQUE is composite with `tenant_id` so the constraint
    # survives an eventual HASH(tenant_id) partitioning of this table —
    # Postgres requires every UNIQUE on a partitioned table to include
    # the partition key. child_nodes + langchain_pg_embedding are
    # already HASH(tenant_id) 16-bucket; this prepares parent_nodes to
    # follow without a forced reseed migration.
    __table_args__ = (
        UniqueConstraint("document_version_id", "parent_index", name="uq_parent_nodes_version_parent_index"),
        UniqueConstraint("parent_id", "tenant_id", name="uq_parent_nodes_parent_id_tenant"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    parent_id = Column(String(64), nullable=False, index=True)
    document_version_id = Column(String(36), ForeignKey("document_versions.id"), nullable=False, index=True)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    parent_index = Column(Integer, nullable=False)
    parent_type = Column(String(50), nullable=False, default="section")
    title = Column(String(1000), nullable=True)
    section_path = Column(Text, nullable=True)
    token_count = Column(Integer, nullable=False, default=0)
    summary_text = Column(Text, nullable=True)
    keyword_text = Column(Text, nullable=True)
    # sha256(PIPELINE_VERSION + "::" + parent_text) — added by
    # alembic 20260512_add_parent_fingerprint. Used by the worker to detect
    # unchanged sections on re-index and clone their vectors instead of
    # calling the embedding API again.
    content_fingerprint = Column(Text, nullable=True, index=True)
    # JSONB to enable `?`/`@>`/`->>` queries without per-row casts.
    # Migrated by alembic 20260429_metadata_jsonb.
    metadata_json = Column(JSONB, nullable=False, default=dict)
    is_active = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
