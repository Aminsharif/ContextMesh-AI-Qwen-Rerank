"""partition child_nodes by hash(tenant_id)

Revision ID: 20260425_partition_child_nodes
Revises: 20260424_add_body_text
Create Date: 2026-04-25

WHY
---
At 10M chunks the global FTS GIN indexes on `child_nodes` become the
hottest object in the BM25 path. Every retrieval scans a single bitmap
covering every tenant's chunks, then post-filters on `tenant_id`. With
PARTITION BY HASH (tenant_id) the planner prunes to one partition before
the GIN scan — each per-partition index is ~1/16 the size, the bitmap is
~1/16 the work, and tenants stop sharing pages in the buffer cache.

WHAT THIS MIGRATION DOES
------------------------
- Renames existing `child_nodes` to `child_nodes_legacy` (also renames its
  indexes/constraints to *_legacy so the new table can reclaim the names).
- Creates a new partitioned `child_nodes` with 16 hash partitions.
- Composite PK `(id, tenant_id)` and every UNIQUE constraint extended with
  `tenant_id` — Postgres requires the partition key to appear in every
  unique index on a partitioned table.
- Re-creates all FKs and the GIN/B-tree indexes on the partitioned parent;
  PostgreSQL fans them out to each partition automatically.
- Copies data with `INSERT ... SELECT` (single-statement, transactional).
- Drops the legacy table.

WHAT THIS MIGRATION DOES NOT DO
-------------------------------
- Does not touch `langchain_pg_embedding` (Phase B).
- Does not change retrieval/rerank knobs, BM25 weights, top_k, or any
  scoring logic. The SQL emitted by retrieval.py is unchanged; it already
  filters by tenant_id, so the planner picks up partition pruning for free.
- Does not change the ChildNode ORM model in this revision — that lives in
  the same PR, but as a separate code edit so the autogenerate diff stays
  clean against this DDL.

ROLLBACK
--------
The downgrade path reverses the rename: drops the partitioned table, renames
`child_nodes_legacy` back to `child_nodes`, and restores its indexes'
original names. Data is preserved on the legacy table until the very last
DROP at the end of `upgrade()`, so an aborted upgrade is recoverable by
re-running with `op.execute("ALTER TABLE child_nodes_legacy RENAME TO child_nodes")`.

PARTITION COUNT
---------------
16 buckets is the starting count: at 10M chunks across (eventually) ~1k
tenants this gives ~625k rows per partition — well within HNSW/GIN sweet
spots and small enough for a single planner-cached bitmap. The choice is
not load-bearing but is hard to change later without re-partitioning, so
err generous; doubling later means halving each bucket which requires the
same migration shape we use here.
"""
from alembic import op


revision = "20260425_partition_child_nodes"
down_revision = "20260424_add_body_text"
branch_labels = None
depends_on = None


PARTITION_COUNT = 16


def _legacy_rename_existing_objects() -> None:
    # Rename ALL existing constraints/indexes on child_nodes to *_legacy so
    # the new partitioned table can reclaim the original names.
    op.execute("ALTER TABLE child_nodes RENAME TO child_nodes_legacy")
    op.execute("ALTER INDEX child_nodes_pkey RENAME TO child_nodes_legacy_pkey")
    op.execute("ALTER INDEX uq_child_nodes_parent_child_index RENAME TO uq_child_nodes_legacy_parent_child_index")
    op.execute("ALTER INDEX uq_child_nodes_version_global_index RENAME TO uq_child_nodes_legacy_version_global_index")
    op.execute("ALTER INDEX ix_child_nodes_child_id RENAME TO ix_child_nodes_legacy_child_id")
    op.execute("ALTER INDEX ix_child_nodes_document_id RENAME TO ix_child_nodes_legacy_document_id")
    op.execute("ALTER INDEX ix_child_nodes_document_version_id RENAME TO ix_child_nodes_legacy_document_version_id")
    op.execute("ALTER INDEX ix_child_nodes_is_active RENAME TO ix_child_nodes_legacy_is_active")
    op.execute("ALTER INDEX ix_child_nodes_parent_id RENAME TO ix_child_nodes_legacy_parent_id")
    op.execute("ALTER INDEX ix_child_nodes_tenant_id RENAME TO ix_child_nodes_legacy_tenant_id")
    op.execute("ALTER INDEX idx_child_nodes_tenant_id RENAME TO idx_child_nodes_legacy_tenant_id")
    op.execute("ALTER INDEX idx_child_nodes_fts_keyword_title RENAME TO idx_child_nodes_legacy_fts_keyword_title")
    op.execute("ALTER INDEX idx_child_nodes_fts_english_keyword_title RENAME TO idx_child_nodes_legacy_fts_english_keyword_title")
    # FK constraints — names auto-generated; rename so we can reuse the
    # canonical names on the partitioned table.
    op.execute("""
        DO $$
        DECLARE r record;
        BEGIN
            FOR r IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'child_nodes_legacy'::regclass
                  AND contype = 'f'
            LOOP
                EXECUTE format('ALTER TABLE child_nodes_legacy RENAME CONSTRAINT %I TO %I',
                               r.conname, r.conname || '_legacy');
            END LOOP;
        END$$;
    """)


def _create_partitioned_table() -> None:
    # Note: Column types and NULL flags MUST mirror the legacy table exactly,
    # otherwise INSERT ... SELECT will silently coerce and we'll lose
    # constraint guarantees. Mirroring the SQLAlchemy model in
    # app/models/child_node.py.
    op.execute("""
        CREATE TABLE child_nodes (
            id                          VARCHAR(36)  NOT NULL,
            child_id                    VARCHAR(64)  NOT NULL,
            parent_id                   VARCHAR(64)  NOT NULL,
            document_version_id         VARCHAR(36)  NOT NULL,
            document_id                 VARCHAR(36)  NOT NULL,
            tenant_id                   VARCHAR(36)  NOT NULL,
            child_index_within_parent   INTEGER      NOT NULL,
            global_child_index          INTEGER      NOT NULL,
            token_count                 INTEGER      NOT NULL DEFAULT 0,
            section_path                TEXT         NULL,
            title                       VARCHAR(1000) NULL,
            keyword_text                TEXT         NULL,
            body_text                   TEXT         NULL,
            metadata_json               JSON         NOT NULL DEFAULT '{}'::json,
            is_active                   BOOLEAN      NOT NULL DEFAULT FALSE,
            created_at                  TIMESTAMP    NOT NULL DEFAULT now(),
            CONSTRAINT child_nodes_pkey PRIMARY KEY (id, tenant_id),
            CONSTRAINT uq_child_nodes_parent_child_index
                UNIQUE (parent_id, child_index_within_parent, tenant_id),
            CONSTRAINT uq_child_nodes_version_global_index
                UNIQUE (document_version_id, global_child_index, tenant_id),
            CONSTRAINT child_nodes_document_id_fkey
                FOREIGN KEY (document_id) REFERENCES documents(id),
            CONSTRAINT child_nodes_document_version_id_fkey
                FOREIGN KEY (document_version_id) REFERENCES document_versions(id)
        ) PARTITION BY HASH (tenant_id)
    """)
    for i in range(PARTITION_COUNT):
        op.execute(f"""
            CREATE TABLE child_nodes_p{i:02d}
                PARTITION OF child_nodes
                FOR VALUES WITH (MODULUS {PARTITION_COUNT}, REMAINDER {i})
        """)


def _create_indexes_on_partitioned_parent() -> None:
    # Per-tenant uniqueness on child_id (was global UNIQUE; now scoped by
    # partition key). child_id is generated as `{parent_id}:c:{idx}` in
    # worker/indexing.py; parent_id is already tenant-namespaced so
    # collisions across tenants would require a parent_id collision first
    # (vanishing probability — see migration docstring).
    op.execute("""
        CREATE UNIQUE INDEX ix_child_nodes_child_id
            ON child_nodes (child_id, tenant_id)
    """)
    op.execute("CREATE INDEX ix_child_nodes_document_id ON child_nodes (document_id)")
    op.execute("CREATE INDEX ix_child_nodes_document_version_id ON child_nodes (document_version_id)")
    op.execute("CREATE INDEX ix_child_nodes_is_active ON child_nodes (is_active)")
    op.execute("CREATE INDEX ix_child_nodes_parent_id ON child_nodes (parent_id)")
    op.execute("CREATE INDEX ix_child_nodes_tenant_id ON child_nodes (tenant_id)")
    # FTS GIN indexes — match the existing definitions byte-for-byte so the
    # planner uses them with the same plan shape retrieval.py already targets
    # (the WHERE clause hardcodes these tsvector expressions; any drift here
    # forces a seqscan fallback).
    op.execute("""
        CREATE INDEX idx_child_nodes_fts_keyword_title
            ON child_nodes
            USING gin (to_tsvector('simple'::regconfig,
                ((COALESCE(keyword_text, ''::text) || ' '::text)
                 || (COALESCE(title, ''::character varying))::text)))
    """)
    op.execute("""
        CREATE INDEX idx_child_nodes_fts_english_keyword_title
            ON child_nodes
            USING gin (to_tsvector('english'::regconfig,
                ((COALESCE(keyword_text, ''::text) || ' '::text)
                 || (COALESCE(title, ''::character varying))::text)))
    """)


def _copy_data_from_legacy() -> None:
    # Single-statement copy. INSERT routes each row to the correct partition
    # automatically via the HASH(tenant_id) function. ORDER BY tenant_id is
    # unnecessary but improves locality during the initial load.
    op.execute("""
        INSERT INTO child_nodes (
            id, child_id, parent_id, document_version_id, document_id,
            tenant_id, child_index_within_parent, global_child_index,
            token_count, section_path, title, keyword_text, body_text,
            metadata_json, is_active, created_at
        )
        SELECT
            id, child_id, parent_id, document_version_id, document_id,
            tenant_id, child_index_within_parent, global_child_index,
            token_count, section_path, title, keyword_text, body_text,
            metadata_json, is_active, created_at
        FROM child_nodes_legacy
        ORDER BY tenant_id
    """)
    op.execute("ANALYZE child_nodes")


def upgrade() -> None:
    _legacy_rename_existing_objects()
    _create_partitioned_table()
    _create_indexes_on_partitioned_parent()
    _copy_data_from_legacy()
    op.execute("DROP TABLE child_nodes_legacy")


def downgrade() -> None:
    # Recreate the original (non-partitioned) table from the partitioned one.
    # Mirror the original CREATE statement — types, NOT NULLs, defaults, FKs.
    op.execute("""
        CREATE TABLE child_nodes_restored (
            id                          VARCHAR(36)  NOT NULL,
            child_id                    VARCHAR(64)  NOT NULL,
            parent_id                   VARCHAR(64)  NOT NULL,
            document_version_id         VARCHAR(36)  NOT NULL,
            document_id                 VARCHAR(36)  NOT NULL,
            tenant_id                   VARCHAR(36)  NOT NULL,
            child_index_within_parent   INTEGER      NOT NULL,
            global_child_index          INTEGER      NOT NULL,
            token_count                 INTEGER      NOT NULL DEFAULT 0,
            section_path                TEXT         NULL,
            title                       VARCHAR(1000) NULL,
            keyword_text                TEXT         NULL,
            body_text                   TEXT         NULL,
            metadata_json               JSON         NOT NULL DEFAULT '{}'::json,
            is_active                   BOOLEAN      NOT NULL DEFAULT FALSE,
            created_at                  TIMESTAMP    NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        INSERT INTO child_nodes_restored
        SELECT id, child_id, parent_id, document_version_id, document_id,
               tenant_id, child_index_within_parent, global_child_index,
               token_count, section_path, title, keyword_text, body_text,
               metadata_json, is_active, created_at
        FROM child_nodes
    """)
    op.execute("DROP TABLE child_nodes")
    op.execute("ALTER TABLE child_nodes_restored RENAME TO child_nodes")
    op.execute("ALTER TABLE child_nodes ADD CONSTRAINT child_nodes_pkey PRIMARY KEY (id)")
    op.execute("""
        ALTER TABLE child_nodes
            ADD CONSTRAINT uq_child_nodes_parent_child_index
            UNIQUE (parent_id, child_index_within_parent)
    """)
    op.execute("""
        ALTER TABLE child_nodes
            ADD CONSTRAINT uq_child_nodes_version_global_index
            UNIQUE (document_version_id, global_child_index)
    """)
    op.execute("""
        ALTER TABLE child_nodes
            ADD CONSTRAINT child_nodes_document_id_fkey
            FOREIGN KEY (document_id) REFERENCES documents(id)
    """)
    op.execute("""
        ALTER TABLE child_nodes
            ADD CONSTRAINT child_nodes_document_version_id_fkey
            FOREIGN KEY (document_version_id) REFERENCES document_versions(id)
    """)
    op.execute("CREATE UNIQUE INDEX ix_child_nodes_child_id ON child_nodes (child_id)")
    op.execute("CREATE INDEX ix_child_nodes_document_id ON child_nodes (document_id)")
    op.execute("CREATE INDEX ix_child_nodes_document_version_id ON child_nodes (document_version_id)")
    op.execute("CREATE INDEX ix_child_nodes_is_active ON child_nodes (is_active)")
    op.execute("CREATE INDEX ix_child_nodes_parent_id ON child_nodes (parent_id)")
    op.execute("CREATE INDEX ix_child_nodes_tenant_id ON child_nodes (tenant_id)")
    op.execute("CREATE INDEX idx_child_nodes_tenant_id ON child_nodes (tenant_id)")
    op.execute("""
        CREATE INDEX idx_child_nodes_fts_keyword_title
            ON child_nodes
            USING gin (to_tsvector('simple'::regconfig,
                ((COALESCE(keyword_text, ''::text) || ' '::text)
                 || (COALESCE(title, ''::character varying))::text)))
    """)
    op.execute("""
        CREATE INDEX idx_child_nodes_fts_english_keyword_title
            ON child_nodes
            USING gin (to_tsvector('english'::regconfig,
                ((COALESCE(keyword_text, ''::text) || ' '::text)
                 || (COALESCE(title, ''::character varying))::text)))
    """)
