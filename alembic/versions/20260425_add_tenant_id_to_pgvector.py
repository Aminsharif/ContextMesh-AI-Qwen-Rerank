"""add tenant_id column + trigger to langchain_pg_embedding (Phase B1)

Revision ID: 20260425_pgvector_tenant_col
Revises: 20260425_partition_child_nodes
Create Date: 2026-04-25

WHY
---
LangChain's PGVector class writes tenant_id ONLY inside `cmetadata` JSONB.
That's fine for a global table but blocks two things we want:

  1. Partition-by-tenant on `langchain_pg_embedding` (Phase B2 — the
     partition key must be a real column, not a JSON path expression).
  2. Partition pruning on dense queries (planner cannot prune by
     `cmetadata->>'tenant_id'`; it can prune by a top-level column).

This migration adds a real top-level `tenant_id TEXT NOT NULL` column,
backfills from existing `cmetadata->>'tenant_id'`, and installs a
BEFORE INSERT trigger that keeps it populated when LangChain (which
knows nothing about this column) writes new rows. The trigger is the
load-bearing piece — without it Phase B2 partitioning would silently
break ingest the first time a new vector lands.

WHAT THIS MIGRATION DOES NOT DO
-------------------------------
- Does not partition the table. That's Phase B2.
- Does not change retrieval/rerank knobs.
- Does not touch the HNSW index or the cmetadata GIN index.

The intermediate state after B1 is fully functional: ingest works, dense
retrieval works, BM25 works. The new column is invisible to LangChain
(it doesn't query it) until B2 starts using it as the partition key.

GUARDRAIL
---------
If any row's cmetadata is missing `tenant_id`, the SET NOT NULL step
will raise. We surface that explicitly with a row count first so the
operator can decide whether to backfill manually before re-running.
"""
from alembic import op
import sqlalchemy as sa


revision = "20260425_pgvector_tenant_col"
down_revision = "20260425_partition_child_nodes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    op.execute("ALTER TABLE langchain_pg_embedding ADD COLUMN IF NOT EXISTS tenant_id TEXT")

    op.execute("""
        UPDATE langchain_pg_embedding
        SET tenant_id = cmetadata->>'tenant_id'
        WHERE tenant_id IS NULL
          AND cmetadata ? 'tenant_id'
    """)

    # Surface any orphan rows BEFORE we lock the column to NOT NULL — much
    # better DX than a generic constraint-violation traceback.
    orphan_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM langchain_pg_embedding WHERE tenant_id IS NULL")
    ).scalar()
    if orphan_count and orphan_count > 0:
        raise RuntimeError(
            f"Cannot enforce NOT NULL on langchain_pg_embedding.tenant_id: "
            f"{orphan_count} rows have no tenant_id in cmetadata. "
            f"Backfill these rows manually before re-running this migration."
        )

    op.execute("ALTER TABLE langchain_pg_embedding ALTER COLUMN tenant_id SET NOT NULL")

    # BEFORE INSERT trigger: copies tenant_id from cmetadata when LangChain's
    # PGVector inserts a row. PGVector emits plain INSERTs via SQLAlchemy
    # bulk_save_objects (no ON CONFLICT, no RETURNING that depends on
    # tenant_id), so this trigger is transparent to the LangChain layer.
    #
    # On UPDATE we DON'T overwrite — once a row's tenant is set we keep it
    # immutable, so even if cmetadata is rewritten the partition routing
    # remains stable.
    op.execute("""
        CREATE OR REPLACE FUNCTION langchain_pg_embedding_set_tenant_id()
        RETURNS trigger AS $$
        BEGIN
            IF NEW.tenant_id IS NULL THEN
                NEW.tenant_id := NEW.cmetadata->>'tenant_id';
            END IF;
            IF NEW.tenant_id IS NULL THEN
                RAISE EXCEPTION 'langchain_pg_embedding insert missing tenant_id (cmetadata=%)', NEW.cmetadata;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)

    op.execute("""
        CREATE TRIGGER trg_langchain_pg_embedding_set_tenant
        BEFORE INSERT ON langchain_pg_embedding
        FOR EACH ROW EXECUTE FUNCTION langchain_pg_embedding_set_tenant_id();
    """)

    # Helpful for the lookup queries used by the delete path while we still
    # have a single (non-partitioned) table. After B2 the per-partition
    # btrees take over and this becomes redundant; we'll drop it then.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_langchain_pg_embedding_tenant_id "
        "ON langchain_pg_embedding (tenant_id)"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_langchain_pg_embedding_set_tenant ON langchain_pg_embedding")
    op.execute("DROP FUNCTION IF EXISTS langchain_pg_embedding_set_tenant_id()")
    op.execute("DROP INDEX IF EXISTS ix_langchain_pg_embedding_tenant_id")
    op.execute("ALTER TABLE langchain_pg_embedding DROP COLUMN IF EXISTS tenant_id")
