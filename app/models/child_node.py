from datetime import datetime
from uuid import uuid4

from sqlalchemy import ARRAY, BigInteger, Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base


class ChildNode(Base):
    __tablename__ = "child_nodes"
    # All UNIQUE constraints include tenant_id because the table is
    # PARTITION BY HASH (tenant_id) — Postgres requires the partition key
    # in every unique index. See alembic
    # 20260425_partition_child_nodes_by_tenant.py for the rationale.
    __table_args__ = (
        UniqueConstraint(
            "parent_id", "child_index_within_parent", "tenant_id",
            name="uq_child_nodes_parent_child_index",
        ),
        UniqueConstraint(
            "document_version_id", "global_child_index", "tenant_id",
            name="uq_child_nodes_version_global_index",
        ),
        UniqueConstraint(
            "child_id", "tenant_id",
            name="ix_child_nodes_child_id",
        ),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    child_id = Column(String(64), nullable=False, index=True)
    parent_id = Column(String(64), nullable=False, index=True)
    document_version_id = Column(String(36), ForeignKey("document_versions.id"), nullable=False, index=True)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    tenant_id = Column(String(36), primary_key=True, nullable=False, index=True)
    child_index_within_parent = Column(Integer, nullable=False)
    global_child_index = Column(Integer, nullable=False)
    token_count = Column(Integer, nullable=False, default=0)
    # L8: NULL is allowed at the schema layer for backward compatibility
    # with legacy rows ingested before the section-detection module was
    # wired in. The INVARIANT enforced at write time
    # (`app/worker/indexing.py::_build_parent_child_documents`) is that
    # every NEW row has a non-empty section_path — it serves as the
    # navigation key for `expand_children_to_parents`-style lookups in
    # `app/agent/retrieval.py`, where adjacency is keyed by
    # `(document_version_id, section_path, parent_index)`.
    #
    # Read-side guard: every retrieval read coerces with
    # `str(row.section_path or "")` so a stray NULL falls into a single
    # implicit "main" bucket — degrades parent-navigation precision but
    # never crashes. Do NOT rely on this; treat NULL as a data-quality
    # bug worth investigating, not an intentional state.
    #
    # Future direction: once we re-ingest legacy rows under
    # `_PIPELINE_VERSION` v3+, this column should flip to NOT NULL via
    # a follow-up migration.
    section_path = Column(Text, nullable=True)
    title = Column(String(1000), nullable=True)
    keyword_text = Column(Text, nullable=True)
    body_text = Column(Text, nullable=True)
    # Dedicated column for ACL tag filtering. Promoted from metadata_json['acl_tags']
    # by alembic 20260512_add_acl_tags_column so retrieval can use a GIN index
    # (c.acl_tags && ARRAY[...]) instead of a sequential JSONB scan.
    acl_tags = Column(ARRAY(String), nullable=False, default=list, server_default="{}")
    # 64-bit SimHash of body_text. Set at ingest time; used by the promotion
    # stage to suppress near-duplicate chunks within the same tenant.
    # See alembic 20260512_add_simhash and app/services/dedup_service.py.
    simhash = Column(BigInteger, nullable=True)
    # JSONB (not JSON) so retrieval queries can use `->`/`?`/`@>` without
    # per-row casts. Migrated by alembic 20260429_metadata_jsonb.
    metadata_json = Column(JSONB, nullable=False, default=dict)
    is_active = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
