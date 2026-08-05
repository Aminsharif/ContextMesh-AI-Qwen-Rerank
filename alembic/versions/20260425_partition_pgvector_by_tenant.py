"""partition langchain_pg_embedding by hash(tenant_id) (Phase B2)

Revision ID: 20260425_partition_pgvector
Revises: 20260425_pgvector_tenant_col
Create Date: 2026-04-25

WHY
---
Carve the global HNSW into 16 per-partition graphs so per-tenant queries
walk a graph ~1/16 the size of the global one. Each partition gets its
own HNSW (m=16, ef_construction=64), GIN(cmetadata), and btree(collection_id).

WHY NO TRIGGER, WHY NO GENERATED COLUMN (the failure surface that bit B2v1)
--------------------------------------------------------------------------
The natural fix for "LangChain doesn't write tenant_id" is one of:
  (a) BEFORE INSERT trigger to copy from cmetadata->>'tenant_id'
  (b) GENERATED ALWAYS AS (cmetadata->>'tenant_id') STORED column

Both are blocked by PostgreSQL:
  (a) PG fires BEFORE INSERT triggers AFTER partition routing has already
      decided which partition the row belongs to. If the trigger then
      changes tenant_id (the partition key), PG raises:
        "moving row to another partition during a BEFORE FOR EACH ROW
         trigger is not supported"
      The first INSERT after Phase B2 hit exactly this.
  (b) Per docs: "A generated column cannot be part of a partition key."
      So we cannot derive tenant_id from cmetadata via a generated column.

The only path left is to populate tenant_id at INSERT time from the
application. We update PgVectorRepository.store_documents in the same
PR to bypass LangChain's bulk_save_objects (which omits tenant_id) and
emit our own INSERT that includes the column. SELECTs continue to go
through LangChain's PGVector unchanged.

WHAT THIS MIGRATION DOES
------------------------
- Drops the BEFORE INSERT trigger + function from B1 (no longer needed —
  the app populates tenant_id directly).
- Renames legacy table + indexes/constraints out of the way.
- Creates partitioned `langchain_pg_embedding` with composite PK
  (uuid, tenant_id), 16 hash partitions on tenant_id, FK preserved.
- Creates HNSW on partitioned parent (pgvector >=0.7 fans it per-partition);
  same knobs (m=16, ef_construction=64) as the original — quality-coupled,
  unchanged.
- Re-creates GIN(cmetadata jsonb_path_ops), btree(collection_id),
  btree(tenant_id).
- INSERT ... SELECT, ANALYZE, drop legacy.

ROLLBACK
--------
downgrade() recreates the legacy single-table shape, copies data back,
restores the BEFORE INSERT trigger so the unpartitioned table is once
again self-populating tenant_id from cmetadata.
"""
from alembic import op


revision = "20260425_partition_pgvector"
down_revision = "20260425_pgvector_tenant_col"
branch_labels = None
depends_on = None


PARTITION_COUNT = 16


def _drop_trigger_and_legacy_rename() -> None:
    # Drop trigger + function from B1. The trigger is incompatible with the
    # partitioned table (see migration docstring). The function becomes
    # unreferenced and is removed too.
    op.execute(
        "DROP TRIGGER IF EXISTS trg_langchain_pg_embedding_set_tenant "
        "ON langchain_pg_embedding"
    )
    op.execute("DROP FUNCTION IF EXISTS langchain_pg_embedding_set_tenant_id()")

    # Rename the table and ALL its indexes/constraints out of the way so
    # the new partitioned table can reclaim the canonical names.
    op.execute("ALTER TABLE langchain_pg_embedding RENAME TO langchain_pg_embedding_legacy")
    op.execute("ALTER INDEX langchain_pg_embedding_pkey RENAME TO langchain_pg_embedding_legacy_pkey")
    op.execute("ALTER INDEX idx_langchain_pg_embedding_collection_id RENAME TO idx_langchain_pg_embedding_legacy_collection_id")
    op.execute("ALTER INDEX idx_langchain_pg_embedding_hnsw RENAME TO idx_langchain_pg_embedding_legacy_hnsw")
    op.execute("ALTER INDEX idx_langchain_pg_embedding_cmetadata_gin RENAME TO idx_langchain_pg_embedding_legacy_cmetadata_gin")
    op.execute("ALTER INDEX ix_langchain_pg_embedding_tenant_id RENAME TO ix_langchain_pg_embedding_legacy_tenant_id")
    op.execute("""
        DO $$
        DECLARE r record;
        BEGIN
            FOR r IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'langchain_pg_embedding_legacy'::regclass
                  AND contype = 'f'
            LOOP
                EXECUTE format('ALTER TABLE langchain_pg_embedding_legacy RENAME CONSTRAINT %I TO %I',
                               r.conname, r.conname || '_legacy');
            END LOOP;
        END$$;
    """)


def _create_partitioned_table() -> None:
    op.execute(f"""
        CREATE TABLE langchain_pg_embedding (
            collection_id   UUID         NULL,
            embedding       vector(384)  NULL,
            document        VARCHAR      NULL,
            cmetadata       JSONB        NULL,
            custom_id       VARCHAR      NULL,
            uuid            UUID         NOT NULL,
            tenant_id       TEXT         NOT NULL,
            CONSTRAINT langchain_pg_embedding_pkey PRIMARY KEY (uuid, tenant_id),
            CONSTRAINT langchain_pg_embedding_collection_id_fkey
                FOREIGN KEY (collection_id) REFERENCES langchain_pg_collection (uuid) ON DELETE CASCADE
        ) PARTITION BY HASH (tenant_id)
    """)
    for i in range(PARTITION_COUNT):
        op.execute(f"""
            CREATE TABLE langchain_pg_embedding_p{i:02d}
                PARTITION OF langchain_pg_embedding
                FOR VALUES WITH (MODULUS {PARTITION_COUNT}, REMAINDER {i})
        """)


def _create_indexes_on_parent() -> None:
    op.execute(
        "CREATE INDEX idx_langchain_pg_embedding_collection_id "
        "ON langchain_pg_embedding (collection_id)"
    )
    op.execute(
        "CREATE INDEX idx_langchain_pg_embedding_cmetadata_gin "
        "ON langchain_pg_embedding USING gin (cmetadata jsonb_path_ops)"
    )
    op.execute(
        "CREATE INDEX ix_langchain_pg_embedding_tenant_id "
        "ON langchain_pg_embedding (tenant_id)"
    )
    # HNSW on partitioned parent. pgvector 0.7+ creates one HNSW per
    # partition automatically. Knobs match the original index.
    op.execute("""
        CREATE INDEX idx_langchain_pg_embedding_hnsw
            ON langchain_pg_embedding
            USING hnsw (embedding vector_cosine_ops)
            WITH (m = 16, ef_construction = 64)
    """)


def _copy_data_from_legacy() -> None:
    op.execute("""
        INSERT INTO langchain_pg_embedding (
            collection_id, embedding, document, cmetadata, custom_id, uuid, tenant_id
        )
        SELECT
            collection_id, embedding, document, cmetadata, custom_id, uuid, tenant_id
        FROM langchain_pg_embedding_legacy
        ORDER BY tenant_id
    """)
    op.execute("ANALYZE langchain_pg_embedding")


def upgrade() -> None:
    _drop_trigger_and_legacy_rename()
    _create_partitioned_table()
    _create_indexes_on_parent()
    _copy_data_from_legacy()
    op.execute("DROP TABLE langchain_pg_embedding_legacy")


def downgrade() -> None:
    op.execute("""
        CREATE TABLE langchain_pg_embedding_restored (
            collection_id   UUID         NULL,
            embedding       vector(384)  NULL,
            document        VARCHAR      NULL,
            cmetadata       JSONB        NULL,
            custom_id       VARCHAR      NULL,
            uuid            UUID         NOT NULL,
            tenant_id       TEXT         NOT NULL
        )
    """)
    op.execute("""
        INSERT INTO langchain_pg_embedding_restored
            (collection_id, embedding, document, cmetadata, custom_id, uuid, tenant_id)
        SELECT collection_id, embedding, document, cmetadata, custom_id, uuid, tenant_id
        FROM langchain_pg_embedding
    """)
    op.execute("DROP TABLE langchain_pg_embedding")
    op.execute("ALTER TABLE langchain_pg_embedding_restored RENAME TO langchain_pg_embedding")

    op.execute("ALTER TABLE langchain_pg_embedding ADD CONSTRAINT langchain_pg_embedding_pkey PRIMARY KEY (uuid)")
    op.execute("""
        ALTER TABLE langchain_pg_embedding
            ADD CONSTRAINT langchain_pg_embedding_collection_id_fkey
            FOREIGN KEY (collection_id) REFERENCES langchain_pg_collection (uuid) ON DELETE CASCADE
    """)
    op.execute("CREATE INDEX idx_langchain_pg_embedding_collection_id ON langchain_pg_embedding (collection_id)")
    op.execute("CREATE INDEX idx_langchain_pg_embedding_cmetadata_gin ON langchain_pg_embedding USING gin (cmetadata jsonb_path_ops)")
    op.execute("CREATE INDEX ix_langchain_pg_embedding_tenant_id ON langchain_pg_embedding (tenant_id)")
    op.execute("""
        CREATE INDEX idx_langchain_pg_embedding_hnsw
            ON langchain_pg_embedding
            USING hnsw (embedding vector_cosine_ops)
            WITH (m = 16, ef_construction = 64)
    """)
    # Restore B1 trigger so the rolled-back unpartitioned table again
    # auto-populates tenant_id from cmetadata.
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
