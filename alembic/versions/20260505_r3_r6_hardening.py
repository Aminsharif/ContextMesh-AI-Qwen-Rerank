"""R3-R6 hardening: dead-letter table, document FK, indexing-job CHECK, parent_nodes composite UNIQUE.

Revision ID: 20260505_r3_r6_hardening
Revises: 20260429_metadata_jsonb
Create Date: 2026-05-05

Bundles four schema changes from the production-grade audit punch list
into one migration so they ship as a single unit:

  R3 (DLQ)   - new `dead_letter_jobs` table for poison messages.
  R4 (FK)    - documents.latest_version_id -> document_versions.id with
               ON DELETE SET NULL. Orphans (rows where latest_version_id
               doesn't match any version) are nulled out before the FK
               is installed; the FK would otherwise fail to create.
  R5 (CHECK) - indexing_jobs.tenant_id loses its '' default and gains a
               `tenant_id <> ''` CHECK. Empty rows are backfilled from
               documents.user_id (the tenant) before the CHECK lands.
  R6 (UNQ)   - parent_nodes UNIQUE on parent_id is replaced by a
               composite UNIQUE on (parent_id, tenant_id). This is
               forward-proof for the eventual HASH(tenant_id) partition
               of parent_nodes — Postgres requires every UNIQUE on a
               partitioned table to include the partition key, and the
               existing single-column UNIQUE would block that migration.

Backfill semantics
------------------
* Empty-string tenant_ids: backfilled from `documents.user_id`. If a
  job's document is missing entirely, the UPDATE leaves it as ''; the
  subsequent CHECK install will fail loudly. That's the right outcome
  — we'd rather block the migration than silently smuggle a broken
  job past the constraint.
* Orphan latest_version_id: nulled. The FK we're installing has ON
  DELETE SET NULL, so this matches the post-install behavior anyway.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "20260505_r3_r6_hardening"
down_revision = "20260429_metadata_jsonb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- R3: dead_letter_jobs --------------------------------------------
    op.create_table(
        "dead_letter_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column("rq_job_id", sa.String(length=120), nullable=False),
        sa.Column("fn_name", sa.String(length=255), nullable=False),
        sa.Column("queue_name", sa.String(length=120), nullable=True),
        sa.Column("document_id", sa.String(length=36), nullable=True),
        sa.Column("indexing_job_id", sa.String(length=36), nullable=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=True),
        sa.Column("args_json", JSONB(), nullable=True),
        sa.Column("kwargs_json", JSONB(), nullable=True),
        sa.Column("error_class", sa.String(length=255), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("traceback_text", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_dead_letter_jobs_rq_job_id", "dead_letter_jobs", ["rq_job_id"])
    op.create_index("ix_dead_letter_jobs_fn_name", "dead_letter_jobs", ["fn_name"])
    op.create_index("ix_dead_letter_jobs_queue_name", "dead_letter_jobs", ["queue_name"])
    op.create_index("ix_dead_letter_jobs_document_id", "dead_letter_jobs", ["document_id"])
    op.create_index("ix_dead_letter_jobs_indexing_job_id", "dead_letter_jobs", ["indexing_job_id"])
    op.create_index("ix_dead_letter_jobs_tenant_id", "dead_letter_jobs", ["tenant_id"])
    op.create_index("ix_dead_letter_jobs_failed_at", "dead_letter_jobs", ["failed_at"])

    # --- R4: documents.latest_version_id FK ------------------------------
    # Null out orphan pointers before installing the constraint; the FK
    # would otherwise fail to validate on existing rows.
    op.execute(
        """
        UPDATE documents
           SET latest_version_id = NULL
         WHERE latest_version_id IS NOT NULL
           AND latest_version_id NOT IN (SELECT id FROM document_versions)
        """
    )
    op.create_foreign_key(
        "fk_documents_latest_version_id",
        source_table="documents",
        referent_table="document_versions",
        local_cols=["latest_version_id"],
        remote_cols=["id"],
        ondelete="SET NULL",
    )

    # --- R5: indexing_jobs.tenant_id CHECK + drop default ----------------
    # Backfill empty tenant_ids from the owning document's user_id.
    op.execute(
        """
        UPDATE indexing_jobs ij
           SET tenant_id = d.user_id
          FROM documents d
         WHERE ij.document_id = d.id
           AND (ij.tenant_id IS NULL OR ij.tenant_id = '')
        """
    )
    # Drop the empty-string server default (if one was inherited from
    # SQLAlchemy autogenerate). DROP DEFAULT is a no-op when none is set.
    op.execute("ALTER TABLE indexing_jobs ALTER COLUMN tenant_id DROP DEFAULT")
    op.create_check_constraint(
        "ck_indexing_jobs_tenant_id_nonempty",
        "indexing_jobs",
        "tenant_id <> ''",
    )

    # --- R6: parent_nodes composite UNIQUE -------------------------------
    # The original unique was a unique INDEX (`ix_parent_nodes_parent_id`,
    # unique=True), not a named constraint. Drop and recreate as
    # non-unique to keep parent_id lookups indexed, then add the
    # composite UniqueConstraint.
    op.drop_index("ix_parent_nodes_parent_id", table_name="parent_nodes")
    op.create_index("ix_parent_nodes_parent_id", "parent_nodes", ["parent_id"])
    op.create_unique_constraint(
        "uq_parent_nodes_parent_id_tenant",
        "parent_nodes",
        ["parent_id", "tenant_id"],
    )


def downgrade() -> None:
    # --- R6 reversal -----------------------------------------------------
    op.drop_constraint("uq_parent_nodes_parent_id_tenant", "parent_nodes", type_="unique")
    op.drop_index("ix_parent_nodes_parent_id", table_name="parent_nodes")
    op.create_index("ix_parent_nodes_parent_id", "parent_nodes", ["parent_id"], unique=True)

    # --- R5 reversal -----------------------------------------------------
    op.drop_constraint("ck_indexing_jobs_tenant_id_nonempty", "indexing_jobs", type_="check")
    op.execute("ALTER TABLE indexing_jobs ALTER COLUMN tenant_id SET DEFAULT ''")

    # --- R4 reversal -----------------------------------------------------
    op.drop_constraint("fk_documents_latest_version_id", "documents", type_="foreignkey")

    # --- R3 reversal -----------------------------------------------------
    op.drop_index("ix_dead_letter_jobs_failed_at", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_tenant_id", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_indexing_job_id", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_document_id", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_queue_name", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_fn_name", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_rq_job_id", table_name="dead_letter_jobs")
    op.drop_table("dead_letter_jobs")
