"""Load synthetic data into the partitioned RAG tables for load-testing.

Creates N synthetic tenants (users) with the email prefix
`loadtest-tenant-` (use `cleanup_synthetic_data.py` to wipe), one
document + one promoted document_version per tenant, then bulk-inserts
M chunks distributed across tenants.

What we generate:
  - Random 384-dim float32 embeddings (numpy). pgvector HNSW only cares
    about dim+count, not semantic meaning, so this measures index/query
    machinery correctly without a 5-hour real-embedding cost.
  - Short token-pool text for child_nodes.keyword_text/body_text. BM25
    ranking will be uniform-ish across queries — fine because we're
    measuring LATENCY, not relevance.
  - Even tenant distribution across the 16 hash partitions: 50 random-UUID
    tenants spread evenly by hash(tenant_id), giving ~3 tenants/partition
    so the partition-pruning win is observable.

Idempotent: re-running with the same scale silently no-ops if the marker
user already exists with the right chunk count. Use --force to reload.

Usage:
    PYTHONPATH=. venv/python.exe scripts/load_synthetic_data.py [--scale 100000] [--tenants 50] [--force]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import uuid
from datetime import datetime

import numpy as np
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

# Ensure app imports work
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import get_settings


TENANT_EMAIL_PREFIX = "loadtest-tenant-"
COLLECTION_NAME = None  # filled at runtime from settings


# Token pool — 80 common-ish words. Each chunk picks 8-20 tokens at random.
# Pool is small enough that BM25 will find some matches for any typical
# query without us needing to engineer correlated ones.
TOKEN_POOL = (
    "alpha beta gamma delta system retrieval index query model embedding "
    "vector dense sparse hybrid context window token chunk parent child "
    "node graph network attention transformer language large pipeline "
    "cache lookup search engine database table column row partition "
    "tenant user document version metadata json filter score rank result "
    "service worker queue job background metric latency throughput memory "
    "compute device gpu cpu thread async batch stream storage backend "
    "primary secondary master replica failover replication shard scale"
).split()


def _connect_psycopg2(connection_string: str):
    # psycopg2 doesn't accept the SQLAlchemy URL prefix
    raw = connection_string.replace("postgresql+psycopg2://", "postgresql://")
    raw = raw.replace("postgresql+asyncpg://", "postgresql://")
    return psycopg2.connect(raw)


def _resolve_collection_uuid(conn, name: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT uuid FROM langchain_pg_collection WHERE name = %s", (name,))
        row = cur.fetchone()
        if not row:
            raise RuntimeError(
                f"Collection {name!r} does not exist in langchain_pg_collection. "
                "Run an ingest first to create it, or insert it manually."
            )
        return str(row[0])


def _ensure_tenant_user(conn, idx: int) -> str:
    """Return user_id for tenant idx, creating if missing. Idempotent."""
    email = f"{TENANT_EMAIL_PREFIX}{idx:03d}@example.com"
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM users WHERE email = %s", (email,))
        row = cur.fetchone()
        if row:
            return str(row[0])
        user_id = str(uuid.uuid4())
        now = datetime.utcnow()
        cur.execute(
            """
            INSERT INTO users
                (id, email, hashed_password, role, is_active, email_verified, created_at, updated_at)
            VALUES (%s, %s, %s, 'user', true, true, %s, %s)
            """,
            (user_id, email, "loadtest-no-login", now, now),
        )
        return user_id


def _ensure_tenant_document_version(conn, user_id: str) -> tuple[str, str]:
    """Return (document_id, document_version_id) for the tenant. Idempotent."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM documents WHERE user_id = %s AND file_name = 'loadtest.bin'",
            (user_id,),
        )
        row = cur.fetchone()
        if row:
            doc_id = str(row[0])
            cur.execute(
                "SELECT id FROM document_versions WHERE document_id = %s LIMIT 1",
                (doc_id,),
            )
            ver_row = cur.fetchone()
            if ver_row:
                return doc_id, str(ver_row[0])

        now = datetime.utcnow()
        doc_id = str(uuid.uuid4())
        cur.execute(
            """
            INSERT INTO documents
                (id, user_id, file_name, file_type, file_size, status, progress_percent, chunk_count, latest_version_id, created_at, updated_at)
            VALUES (%s, %s, 'loadtest.bin', 'application/octet-stream', 1024, 'completed', 100, NULL, NULL, %s, %s)
            """,
            (doc_id, user_id, now, now),
        )

        ver_id = str(uuid.uuid4())
        cur.execute(
            """
            INSERT INTO document_versions
                (id, document_id, tenant_id, version_no, is_active, promotion_status,
                 checksum_sha256, content_fingerprint, raw_object_uri,
                 embedding_model_name, embedding_version,
                 schema_compatibility, lifecycle_stage, ingestion_stage,
                 dense_asset_ready, sparse_asset_ready, validation_passed,
                 reindex_required, storage_tier, soft_deleted, legal_hold,
                 parent_count, child_count, created_at, promoted_at, validated_at)
            VALUES (%s, %s, %s, 1, true, 'promoted',
                    'loadtest-sha256', 'loadtest-fp', 'memory://loadtest',
                    'all-MiniLM-L6-v2', 'default',
                    'compatible', 'promoted', 'indexed',
                    true, true, true,
                    false, 'hot', false, false,
                    0, 0, %s, %s, %s)
            """,
            (ver_id, doc_id, user_id, now, now, now),
        )
        cur.execute(
            "UPDATE documents SET latest_version_id = %s WHERE id = %s",
            (ver_id, doc_id),
        )
        return doc_id, ver_id


def _vector_literal(vec: np.ndarray) -> str:
    # pgvector accepts text "[1.0,2.0,...]" cast to vector
    return "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"


def _generate_chunk_text(rng: random.Random) -> tuple[str, str]:
    """Return (keyword_text, body_text). Mostly disjoint pools to give BM25
    something less-than-trivial to score on."""
    n_kw = rng.randint(6, 14)
    n_body = rng.randint(20, 50)
    keyword = " ".join(rng.choices(TOKEN_POOL, k=n_kw))
    body = " ".join(rng.choices(TOKEN_POOL, k=n_body))
    return keyword, body


HNSW_INDEX_NAME = "idx_langchain_pg_embedding_hnsw"
HNSW_RECREATE_SQL = """
    CREATE INDEX idx_langchain_pg_embedding_hnsw
        ON langchain_pg_embedding
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
"""


def _drop_hnsw_if_present(conn) -> bool:
    """Return True if the HNSW index existed and was dropped."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM pg_indexes WHERE schemaname='public' AND indexname=%s",
            (HNSW_INDEX_NAME,),
        )
        if not cur.fetchone():
            return False
        # DROP on the partitioned-parent index cascades to every per-partition
        # HNSW PG built underneath (e.g. langchain_pg_embedding_p07_embedding_idx).
        cur.execute(f"DROP INDEX {HNSW_INDEX_NAME}")
    conn.commit()
    return True


def _recreate_hnsw(conn) -> None:
    # Default `maintenance_work_mem` is 64MB on stock Postgres, far too small
    # for HNSW builds at 1M+ vectors × 384 dims — the build will silently
    # thrash or fail without surfacing a useful error. Raise it for THIS
    # SESSION ONLY (no postgresql.conf change). 1GB is enough for ~10M
    # vectors at this dimension; bump higher if you have more RAM and a
    # larger corpus. max_parallel_maintenance_workers=4 lets PG split the
    # 16-partition build across cores.
    print(f"loader: recreating HNSW (m=16, ef_construction=64) — slow at scale...")
    t0 = time.perf_counter()
    with conn.cursor() as cur:
        cur.execute("SET maintenance_work_mem = '1GB'")
        cur.execute("SET max_parallel_maintenance_workers = 4")
        cur.execute(HNSW_RECREATE_SQL)
    conn.commit()
    print(f"loader: HNSW rebuild done in {time.perf_counter() - t0:.1f}s")


def load(scale: int, tenants: int, force: bool, batch_size: int, bulk_load: bool) -> None:
    settings = get_settings()
    global COLLECTION_NAME
    COLLECTION_NAME = settings.PGVECTOR_COLLECTION_NAME

    print(
        f"loader: scale={scale:,}  tenants={tenants}  collection={COLLECTION_NAME!r}  "
        f"batch_size={batch_size}  bulk_load={bulk_load}"
    )

    conn = _connect_psycopg2(settings.PGVECTOR_CONNECTION_STRING)
    conn.autocommit = False
    try:
        collection_uuid = _resolve_collection_uuid(conn, COLLECTION_NAME)
        print(f"loader: collection_uuid={collection_uuid}")

        # 1. Ensure synthetic tenants + their docs/versions exist
        tenant_ctxs: list[tuple[str, str, str]] = []  # (user_id, document_id, document_version_id)
        for i in range(tenants):
            user_id = _ensure_tenant_user(conn, i)
            doc_id, ver_id = _ensure_tenant_document_version(conn, user_id)
            tenant_ctxs.append((user_id, doc_id, ver_id))
        conn.commit()
        print(f"loader: ensured {len(tenant_ctxs)} synthetic tenants")

        # Idempotency check: how many synthetic chunks already exist?
        with conn.cursor() as cur:
            existing_user_ids = [t[0] for t in tenant_ctxs]
            cur.execute(
                "SELECT count(*) FROM child_nodes WHERE tenant_id = ANY(%s)",
                (existing_user_ids,),
            )
            existing_count = int(cur.fetchone()[0])
        if existing_count >= scale and not force:
            print(f"loader: {existing_count:,} synthetic chunks already loaded (>= {scale:,}). Pass --force to reload.")
            return
        if existing_count > 0 and force:
            print(f"loader: --force given; deleting {existing_count:,} existing chunks for these tenants...")
            with conn.cursor() as cur:
                cur.execute("DELETE FROM child_nodes WHERE tenant_id = ANY(%s)", (existing_user_ids,))
                cur.execute("DELETE FROM langchain_pg_embedding WHERE tenant_id = ANY(%s)", (existing_user_ids,))
            conn.commit()
            print("loader: existing chunks dropped")

        # 2. Pre-allocate row distribution. Equal split keeps tenant
        #    distribution simple — partition pruning cares about the
        #    hash-spread of tenant_ids, not the per-tenant chunk count.
        #    (If you want skewed distribution, swap in a Zipf draw here.)
        per_tenant = scale // tenants
        leftover = scale - (per_tenant * tenants)
        chunks_per_tenant = [per_tenant + (1 if i < leftover else 0) for i in range(tenants)]
        print(f"loader: chunks per tenant min/max = {min(chunks_per_tenant)} / {max(chunks_per_tenant)}")

        rng = random.Random(42)
        np_rng = np.random.default_rng(42)

        # If --bulk-load, drop the HNSW index BEFORE the INSERTs. HNSW
        # maintains itself per-row at INSERT time (graph rewiring), which
        # at 1M scale would dominate the load. Dropping before and
        # rebuilding after is the canonical pgvector bulk-load pattern —
        # typical 5-10x speedup. Other indexes (GIN on cmetadata, btree
        # on tenant_id/collection_id) are cheap to maintain incrementally.
        hnsw_was_dropped = False
        if bulk_load:
            hnsw_was_dropped = _drop_hnsw_if_present(conn)
            if hnsw_was_dropped:
                print("loader: dropped HNSW index for bulk-load mode")

        # 3. Bulk INSERT in batches. We insert into child_nodes and
        #    langchain_pg_embedding in lockstep so each chunk has both
        #    halves (BM25 + dense) for the same UUID.
        total_inserted = 0
        t_start = time.perf_counter()
        with conn.cursor() as cur:
            child_buf: list[tuple] = []
            emb_buf: list[tuple] = []

            def flush():
                nonlocal child_buf, emb_buf, total_inserted
                if not child_buf:
                    return
                psycopg2.extras.execute_values(
                    cur,
                    """
                    INSERT INTO child_nodes
                        (id, child_id, parent_id, document_version_id, document_id, tenant_id,
                         child_index_within_parent, global_child_index, token_count,
                         section_path, title, keyword_text, body_text, metadata_json,
                         is_active, created_at)
                    VALUES %s
                    """,
                    child_buf,
                    template=(
                        "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::json, %s, %s)"
                    ),
                    page_size=batch_size,
                )
                psycopg2.extras.execute_values(
                    cur,
                    """
                    INSERT INTO langchain_pg_embedding
                        (uuid, collection_id, embedding, document, cmetadata, custom_id, tenant_id)
                    VALUES %s
                    """,
                    emb_buf,
                    template="(%s, %s, %s::vector, %s, %s::jsonb, %s, %s)",
                    page_size=batch_size,
                )
                total_inserted += len(child_buf)
                child_buf = []
                emb_buf = []
                conn.commit()

            global_child_index_by_tenant = {t[0]: 0 for t in tenant_ctxs}
            now = datetime.utcnow()
            for tenant_idx, (user_id, doc_id, ver_id) in enumerate(tenant_ctxs):
                count = chunks_per_tenant[tenant_idx]
                for local_i in range(count):
                    chunk_uuid = str(uuid.uuid4())
                    parent_id = f"{user_id}:p:{local_i // 8}"
                    child_idx = (local_i % 8) + 1
                    global_child_index_by_tenant[user_id] += 1
                    keyword, body = _generate_chunk_text(rng)
                    vec = np_rng.standard_normal(384, dtype=np.float32)
                    # L2-normalize so cosine distance behaves like a unit-vector ANN test
                    vec /= max(1e-12, float(np.linalg.norm(vec)))
                    vec_lit = _vector_literal(vec)
                    cmetadata = json.dumps({
                        "tenant_id": user_id,
                        "user_id": user_id,
                        "document_id": doc_id,
                        "document_version_id": ver_id,
                        "chunk_id": f"chunk-{chunk_uuid}",
                        "child_id": f"chunk-{chunk_uuid}",
                        "parent_id": parent_id,
                    })

                    child_buf.append((
                        chunk_uuid, f"chunk-{chunk_uuid}", parent_id, ver_id, doc_id, user_id,
                        child_idx, global_child_index_by_tenant[user_id], 32,
                        None, None, keyword, body, cmetadata, True, now,
                    ))
                    emb_buf.append((
                        chunk_uuid, collection_uuid, vec_lit, body, cmetadata,
                        f"chunk-{chunk_uuid}", user_id,
                    ))

                    if len(child_buf) >= batch_size:
                        flush()
                        elapsed = time.perf_counter() - t_start
                        rate = total_inserted / max(0.001, elapsed)
                        print(f"loader: {total_inserted:>9,} / {scale:,} rows  ({rate:8.0f} rows/s, {elapsed:6.1f}s elapsed)")
            flush()
            print(f"loader: {total_inserted:>9,} rows inserted total")

        # 4. Recreate HNSW if we dropped it for bulk-load mode
        if hnsw_was_dropped:
            _recreate_hnsw(conn)

        # 5. ANALYZE so the planner has fresh stats for the bench
        print("loader: ANALYZE child_nodes ...")
        with conn.cursor() as cur:
            cur.execute("ANALYZE child_nodes")
            cur.execute("ANALYZE langchain_pg_embedding")
        conn.commit()

        elapsed = time.perf_counter() - t_start
        print(f"loader: done in {elapsed:.1f}s ({total_inserted/max(0.001,elapsed):.0f} rows/s)")
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", type=int, default=100_000, help="total chunks to load")
    parser.add_argument("--tenants", type=int, default=50, help="number of synthetic tenants")
    parser.add_argument("--batch-size", type=int, default=2000, help="INSERT batch size")
    parser.add_argument("--force", action="store_true", help="drop existing synthetic data and reload")
    parser.add_argument(
        "--bulk-load",
        action="store_true",
        help="drop HNSW index before INSERT and recreate after (much faster at scale)",
    )
    args = parser.parse_args()
    load(args.scale, args.tenants, args.force, args.batch_size, args.bulk_load)


if __name__ == "__main__":
    main()
