"""L7: ON DELETE CASCADE for ResolvedAclSnapshot and RetrievalLogHit.

Revision ID: 20260510_l7_cascade_fks
Revises: 20260509_l3_refresh_device_bind
Create Date: 2026-05-10

Both tables are detail-children of a parent that gets deleted on its own
schedule (documents / document_versions / retrieval_logs). Leaving the
FK without a cascade rule means deleting the parent today raises an FK
violation OR succeeds and leaves orphans — depending on whether the
caller remembers to wipe the children first. Both outcomes are bugs.

The convention elsewhere in the schema (see `child_nodes`, `parent_nodes`
FKs to `document_versions`) is `ON DELETE CASCADE`. This migration
brings these two stragglers into line.

The data path: drop existing FK constraint, recreate with `ondelete='CASCADE'`.
No data movement. Postgres-only — SQLite (used for tests) doesn't enforce
FK cascades the same way; the model-layer change above documents intent
for both engines.
"""

from alembic import op


revision = "20260510_l7_cascade_fks"
down_revision = "20260509_l3_refresh_device_bind"
branch_labels = None
depends_on = None


# Constraint names from the original migrations. Alembic autogen names
# them deterministically as `<table>_<column>_fkey` when they were created
# without an explicit name — that's the case here (see migration 0012).
_ACL_SNAPSHOT_TABLE = "resolved_acl_snapshots"
_ACL_DOC_VER_FK = "resolved_acl_snapshots_document_version_id_fkey"
_ACL_DOC_FK = "resolved_acl_snapshots_document_id_fkey"

_HIT_TABLE = "retrieval_log_hits"
_HIT_LOG_FK = "retrieval_log_hits_retrieval_log_id_fkey"


def upgrade() -> None:
    # resolved_acl_snapshots: document_version_id -> CASCADE
    op.drop_constraint(_ACL_DOC_VER_FK, _ACL_SNAPSHOT_TABLE, type_="foreignkey")
    op.create_foreign_key(
        _ACL_DOC_VER_FK,
        _ACL_SNAPSHOT_TABLE,
        "document_versions",
        ["document_version_id"],
        ["id"],
        ondelete="CASCADE",
    )
    # resolved_acl_snapshots: document_id -> CASCADE
    op.drop_constraint(_ACL_DOC_FK, _ACL_SNAPSHOT_TABLE, type_="foreignkey")
    op.create_foreign_key(
        _ACL_DOC_FK,
        _ACL_SNAPSHOT_TABLE,
        "documents",
        ["document_id"],
        ["id"],
        ondelete="CASCADE",
    )
    # retrieval_log_hits: retrieval_log_id -> CASCADE
    op.drop_constraint(_HIT_LOG_FK, _HIT_TABLE, type_="foreignkey")
    op.create_foreign_key(
        _HIT_LOG_FK,
        _HIT_TABLE,
        "retrieval_logs",
        ["retrieval_log_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    # Reverse: drop cascading FK and recreate with default RESTRICT.
    op.drop_constraint(_HIT_LOG_FK, _HIT_TABLE, type_="foreignkey")
    op.create_foreign_key(
        _HIT_LOG_FK,
        _HIT_TABLE,
        "retrieval_logs",
        ["retrieval_log_id"],
        ["id"],
    )
    op.drop_constraint(_ACL_DOC_FK, _ACL_SNAPSHOT_TABLE, type_="foreignkey")
    op.create_foreign_key(
        _ACL_DOC_FK,
        _ACL_SNAPSHOT_TABLE,
        "documents",
        ["document_id"],
        ["id"],
    )
    op.drop_constraint(_ACL_DOC_VER_FK, _ACL_SNAPSHOT_TABLE, type_="foreignkey")
    op.create_foreign_key(
        _ACL_DOC_VER_FK,
        _ACL_SNAPSHOT_TABLE,
        "document_versions",
        ["document_version_id"],
        ["id"],
    )
