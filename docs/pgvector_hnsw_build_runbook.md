# pgvector HNSW Build Runbook

## Goal

Build or rebuild the HNSW index on `langchain_pg_embedding` (or any per-tenant partition of it) at scale without the silent hang we hit at 1M.

## Why this matters

`langchain_pg_embedding` is `PARTITION BY HASH (tenant_id)` with 16 partitions. The HNSW index is declared on the partitioned parent and PG materializes one HNSW per partition. At million-scale the build is memory-intensive — the default `maintenance_work_mem = 64MB` is far too small and PG either thrashes, OOMs, or appears to hang silently with the client connection stuck on `ClientRead`.

## Required settings (per session, not server-wide)

```sql
SET maintenance_work_mem = '1GB';
SET max_parallel_maintenance_workers = 4;
```

Apply these in the **same session** that runs `CREATE INDEX`. They're session-only — no `postgresql.conf` change, no server restart, no impact on other clients.

Sizing guide:

| Corpus size (chunks) | `maintenance_work_mem` | `max_parallel_maintenance_workers` |
|---|---|---|
| ≤ 100k | 256 MB | 2 |
| 100k–1M | 1 GB | 4 |
| 1M–10M | 2–4 GB | 4–8 |
| > 10M | drop+rebuild per partition; tune empirically |

`maintenance_work_mem` should comfortably hold one partition's vectors in memory (`partition_rows × dim × 4 bytes × ~3` for graph overhead). At 384 dims and 625k rows/partition (10M / 16), one partition is ≈ 1 GB raw + graph; 2 GB header room is safe.

## Build commands

### Drop + recreate the parent HNSW (covers all 16 partitions)

```sql
DROP INDEX IF EXISTS idx_langchain_pg_embedding_hnsw;
SET maintenance_work_mem = '1GB';
SET max_parallel_maintenance_workers = 4;
CREATE INDEX idx_langchain_pg_embedding_hnsw
    ON langchain_pg_embedding
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
ANALYZE langchain_pg_embedding;
```

`m` and `ef_construction` are quality knobs — keep them at 16/64 unless you have approval to change (they affect recall).

### Rebuild ONE partition only (incremental work)

```sql
SET maintenance_work_mem = '1GB';
DROP INDEX IF EXISTS langchain_pg_embedding_p07_embedding_idx;
CREATE INDEX langchain_pg_embedding_p07_embedding_idx
    ON langchain_pg_embedding_p07
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
ANALYZE langchain_pg_embedding_p07;
```

A single-partition rebuild is much cheaper than a full rebuild — ~7 min for 60k rows on local hardware vs ~11 min for 1M total.

### Bulk ingest pattern

For loads ≥ 100k rows, drop HNSW first, INSERT, recreate. `scripts/load_synthetic_data.py --bulk-load` does this; the helper `_recreate_hnsw` in that script applies the session settings above.

## Verifying the build is in flight

```sql
SELECT relid::regclass AS tbl, phase,
       blocks_total, blocks_done, tuples_done,
       partitions_total, partitions_done
FROM pg_stat_progress_create_index;
```

`partitions_done` increments as each per-partition HNSW finishes. If this view is empty AND `pg_stat_activity` shows no `CREATE INDEX`, the build has stopped.

## Symptom: silent hang

You'll see:
- Client log frozen at "creating index..."
- `pg_stat_activity` shows your loader's connection idle on `Client/ClientRead` for many minutes
- Another connection sitting on `ROLLBACK`
- `pg_stat_progress_create_index` empty
- No HNSW index present

This is the under-sized `maintenance_work_mem` pattern.

### Recovery

```sql
-- Find and terminate the hung connections
SELECT pid, application_name, state,
       extract(epoch from (now() - state_change)) AS idle_seconds
FROM pg_stat_activity
WHERE datname = current_database()
  AND state = 'idle'
  AND now() - state_change > interval '5 minutes';

SELECT pg_terminate_backend(<pid>);
```

Then re-run the `CREATE INDEX` from a fresh session with the correct settings above.

## Time budget reference (this hardware, 384-dim vectors, m=16, ef_construction=64)

| Scale | INSERT (HNSW dropped) | HNSW rebuild | Total |
|---|---|---|---|
| 10k | ~17 s | ~32 s | ~90 s |
| 100k | ~3 min | (was inline; bulk-mode untested at 100k) | — |
| 1M | ~27 min | ~11 min | ~40 min |
| 10M (extrapolated) | ~4.5 hr | ~2 hr | ~7 hr |

For 10M+ ingests, batch by partition and use `--bulk-load` per partition rather than one full rebuild.

## Cross-references

- Migration: `alembic/versions/20260425_partition_pgvector_by_tenant.py`
- Loader: `scripts/load_synthetic_data.py`
- Same-session settings live in `_recreate_hnsw` in that loader; mirror them in any future bulk-load tooling.
