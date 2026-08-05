# ContextMesh-AI Architecture

> Last updated: 2026-05-08 (L10 — Tier 4 hardening). This is the unified
> architecture reference. The runbooks under `docs/` go deep on
> operational mechanics; this doc gives the shape of the system so a
> reader can map any of those runbooks to its place in the whole.

## 1. What this service does

ContextMesh-AI is a **multi-tenant Retrieval-Augmented Generation (RAG)
service** with three external surfaces:

1. **Document ingestion API** — uploads, URL ingestion, indexing-job status.
2. **Retrieval / chat API** — hybrid (vector + BM25 + reranker) retrieval
   wrapped in a LangGraph-compatible thread/run interface.
3. **Admin / observability API** — provider config, usage analytics,
   release-readiness, evaluation reports, audit log.

It runs as a FastAPI app + an RQ worker pool against a Postgres database
(with `pgvector` for embeddings) and Redis (for queues + runtime state).

## 2. Top-level deployment shape

```
                 ┌──────────────────────────┐
                 │       Web frontend       │
                 │  (Next.js, web/ folder)  │
                 └────────────┬─────────────┘
                              │ HTTPS, Bearer JWT
                              ▼
   ┌─────────────────────────────────────────────────────┐
   │                FastAPI app  (app/main.py)           │
   │  ┌───────────────┐  ┌──────────────┐                │
   │  │ Middleware    │  │ Routers      │                │
   │  │ • CORS        │  │ /api/v1/auth │                │
   │  │ • RequestID   │  │ /api/v1/user │                │
   │  │ • CSP / HSTS  │  │ /ingest /llm │                │
   │  │ • OriginGuard │  │ /retrieval   │                │
   │  │ • RateLimit   │  │ /vector-stores│               │
   │  └───────────────┘  │ langgraph    │                │
   │                     └──────┬───────┘                │
   │                            ▼                        │
   │             Service layer  (app/services/*)         │
   │   AuthService · LanggraphService · IngestService    │
   │   LLMProviderService · RetrievalEvaluationService   │
   │            ▼                            ▼           │
   │  Repositories (SQLAlchemy)        Agent / retrieval │
   │  app/repositories/*.py            app/agent/*.py    │
   └────────┬─────────────────────────────────┬──────────┘
            │                                 │
            │ SQL                             │ vector / BM25 / rerank
            ▼                                 ▼
     ┌──────────────┐                ┌────────────────────┐
     │  Postgres    │                │ pgvector tables    │
     │  + pgvector  │◀───same DB────▶│ (partitioned)      │
     └──────┬───────┘                └────────────────────┘
            ▲
            │ enqueue / claim_lease / heartbeat
            │
   ┌────────┴─────────────────────────────────────────────┐
   │       RQ Worker  (app/worker/indexing.py)            │
   │   Stages: raw → extracted → chunked → embedded →     │
   │           bm25 → vectors → committed → promoted      │
   │   Idempotent per-stage (M11), cancellation-aware     │
   └──────────────────────────┬───────────────────────────┘
                              │ runtime state
                              ▼
                       ┌─────────────┐
                       │   Redis     │
                       │ (queue +    │
                       │  cache +    │
                       │  cancel/    │
                       │  run-state) │
                       └─────────────┘
```

## 3. Tenant partitioning model

**This is the single most important shape to understand before changing
retrieval or ingest code.**

`child_nodes` and `langchain_pg_embedding` are `PARTITION BY HASH
(tenant_id)` with **16 buckets**. The unique constraints all include
`tenant_id` because Postgres requires the partition key in every unique
index on a partitioned table.

Practical consequences:

- **Every read SQL must pin `tenant_id` at the top level** so the planner
  prunes to one partition. `WHERE tenant_id = :tenant_id AND ...` first
  — never inside an OR or behind a CTE that hides the constant.
- **Writes must include `tenant_id`** in every row construction; the
  default of `""` on `IndexingJob` was tightened (R5) for exactly this
  reason — empty-string tenant routes to a real partition and corrupts
  isolation.
- **`parent_nodes` is NOT partitioned today** (`relkind='r'`). The R6
  forward-proofing change moved its UNIQUE to include `tenant_id` so a
  future partition migration won't require rewriting the constraint.

Migrations that established this:
- `20260425_partition_child_nodes_by_tenant.py`
- `20260425_partition_pgvector_by_tenant.py`
- `20260425_add_tenant_id_to_pgvector.py`

## 4. Ingestion pipeline (8 stages)

Driven by `app/worker/indexing.py`. Each stage commits before advancing
so a worker crash mid-pipeline doesn't lose work irretrievably (S6
transactional rollback added per-stage `try/except + db.rollback()` and
M11 added per-stage idempotency keys).

```
   raw           upload landed in storage; row in indexing_jobs
    ↓
   extracted     PDF/HTML/etc. → markdown; section_detection runs
    ↓
   chunked       parent (≈2.5k tokens) + child (≈500 tokens) split
    ↓
   embedded      embeddings produced (CachingEmbeddings wrapper)
    ↓
   bm25          tsvector / body_text populated for hybrid search
    ↓
   vectors       child rows + pgvector embeddings inserted
    ↓
   committed     parent_nodes / child_nodes commit; ACL snapshot taken
    ↓
   promoted      revision activated; old revision retired (R-)
```

Cross-cutting properties:

- **Cancellation checkpoints (R2)**: between every stage, the worker
  reads `runtime_state_store.is_run_cancel_requested(run_id)` and bails
  cleanly if set. Cancellation propagates from FastAPI → Redis → worker.
- **Stage idempotency (M11)**: `indexing_jobs.stage_completion_states`
  JSONB stores per-stage `{completed_at, fingerprint}`. A retry that
  finds a completed stage with matching fingerprint skips it, preserving
  embedding API spend.
- **Failure → DLQ (R3)**: after `INDEX_MAX_RETRIES`, RQ's
  `failure_callback` writes to `dead_letter_jobs`. Ops alerting reads
  from there.
- **Hierarchy builder (M10, opt-in)**: when
  `ENTERPRISE_HIERARCHY_BUILDER_ENABLED=true`, the chunker uses the
  section-detection `build_hierarchy()` to produce one parent per leaf
  section instead of fixed-size parents. Off by default until evals
  confirm parity — it's a re-ingest-everything decision when flipped.

## 5. Retrieval flow

Driven by `app/agent/retrieval.py`. Roughly:

```
   user query
       │
       ▼
   query rewrite + expansion (ENTERPRISE_QUERY_OPTIMIZER_*)
       │
       ▼
   ┌───────────────┐    ┌──────────────┐
   │ Vector search │    │ BM25 search  │  (parallel, both tenant-scoped)
   │ pgvector HNSW │    │ tsvector +   │
   └───────┬───────┘    │ body_text    │
           │            └──────┬───────┘
           ▼                   ▼
        merge + dedup (RRF / score-weighted)
           │
           ▼
        rerank (BGE local OR remote rerank service)
           │
           ▼
        expand_children_to_parents + adjacency hop
           │
           ▼
        context packing (section_stitch / fixed-size)
           │
           ▼
        LLM generation with citation enforcement
           │
           ▼
        retrieval_logs + retrieval_log_hits written
        (M3 metrics + M9 eager-load fix in this path)
```

**Quality knobs are quality-coupled.** Per the standing memory rule, do
NOT tune `MERGED_DOCS`, `RERANKED_DOCS`, `BGE_BATCH_SIZE_*`,
`QUERY_COUNT`, BM25 weights, or HNSW `ef_search` without explicit
sign-off — they belong in a separate retrieval-quality PR with eval
data.

## 6. Authentication, sessions, and audit

- **Access tokens (HS256)**: 30-minute lifetime, signed with `JWT_SECRET_KEY`.
- **Refresh tokens**: 7-day per-token lifetime, hard chain cap at
  `REFRESH_TOKEN_CHAIN_MAX_DAYS` (R9), revoke-on-refresh, optional
  device binding (L3) by sha256(UA || normalized-IP) at first login.
- **Email verification (R8)**: 24h TTL, single-use, invalidated on next login.
- **Rate limits (S7)**: per-IP and per-(IP+email) on auth endpoints via
  `slowapi`.
- **Audit log (L2)**: every privileged action (user delete, role change,
  password reset, LLM provider mutations) writes to `admin_audit_logs`
  via `AdminAuditService`. Failures here NEVER block the underlying
  action — degrades to a `logger.exception` line. This is the table
  compliance reviewers (SOC2, GDPR) read.

## 7. Observability stack

| Concern              | Where                                                 |
|----------------------|-------------------------------------------------------|
| Structured logging   | `app/core/logging.py` (JSON formatter, contextvars)   |
| Request correlation  | `RequestLoggingMiddleware` injects `request_id`       |
| Metrics              | `/metrics` Prometheus exposition (M3)                 |
| Health / readiness   | `/health` + `/ready` (S3) — wired into k8s liveness   |
| PII redaction        | `PiiRedactionFilter` on every log handler (M4)        |
| Per-tenant audit     | `retrieval_logs` + `retrieval_log_hits`               |
| Admin audit          | `admin_audit_logs` (L2)                               |

`request_id` flows from FastAPI middleware → service → repository →
worker (`set_job_id`) so a single user query can be traced end-to-end
through the JSON log stream.

## 8. Multi-process state (runtime_state_store)

`app/services/runtime_state_store.py` is the **only** safe place to
store cross-request runtime state (cancellation flags, run registry,
result cache). Per-process `_LOCAL_*` dicts are fallback-only and MUST
NOT be relied on in production:

- `ENTERPRISE_RUNTIME_STATE_MODE=redis_required` is **mandatory in
  production** (R10, enforced by `Settings.validate_required_production_secrets`).
- The fallback exists for local dev when Redis is genuinely unavailable;
  flipping a multi-worker gunicorn deploy to fallback silently desyncs
  cancellation and result cache across workers.

## 9. Data lifecycle / retention

- **Hot retrieval audit**: 30 days (`RETRIEVAL_AUDIT_HOT_RETENTION_DAYS`)
- **Warm retention**: 90 days
- **Cold retention**: 365 days
- **Thread state manifests**: 30 days (`THREAD_STATE_MANIFEST_RETENTION_DAYS`)
- **Document soft-delete**: `document_versions.soft_deleted` /
  `legal_hold` excluded from `list_by_user_id`
- **Cascade rules (L7)**: `resolved_acl_snapshots` and
  `retrieval_log_hits` use `ON DELETE CASCADE` — deleting a parent row
  cleans children automatically.

## 10. External dependencies

| Service          | Required? | Used for                                  |
|------------------|-----------|-------------------------------------------|
| Postgres         | Yes       | All persistent state, pgvector embeddings |
| Redis            | Yes (prod)| RQ queue, runtime state, semantic cache   |
| LLM provider     | Yes       | Generation; configured per tenant         |
| Embedding provider | Yes     | Embeddings; HuggingFace local fallback    |
| Reranker         | Yes       | Local BGE OR remote rerank service        |
| Vector backend   | Yes       | pgvector default; Pinecone/Weaviate/Qdrant via `VECTOR_STORE_PROVIDER` |
| SMTP             | Optional  | Verification/reset emails                 |

All external calls are **timeout-bounded** (S5) and most have circuit
breakers (M8). Provider-specific timeouts via `LLM_REQUEST_TIMEOUT_SECONDS`
and `EMBEDDING_REQUEST_TIMEOUT_SECONDS`.

## 11. Code map (where to look)

```
app/
├── main.py                  FastAPI app factory, middleware, lifespan
├── core/
│   ├── config.py            Settings + production-mode weak-secret check
│   ├── database.py          SQLAlchemy engine + Session factory
│   ├── logging.py           JSON formatter, contextvars, PII redaction
│   ├── security.py          JWT signing, password hashing, Fernet
│   ├── dependencies.py      FastAPI deps (get_current_user, require_admin)
│   └── metrics.py           Prometheus exposition
├── middleware/
│   ├── request_logging.py   Correlation ID injection
│   ├── security_headers.py  CSP, HSTS, OriginGuard
│   └── rate_limit.py        slowapi setup
├── api/v1/                  Routers: auth, user, ingest, llm, retrieval,
│                            vector, langgraph_api
├── services/                Business logic (one per domain)
├── repositories/            SQLAlchemy boundary (commits before return)
├── models/                  SQLAlchemy ORM
├── schemas/                 Pydantic request/response (extra='forbid'
│                            on requests per L1)
├── agent/                   Retrieval + generation graph
├── ingest/                  Section detection, chunking, embedding cache
├── worker/                  RQ workers (indexing.py is the big one)
└── queue/                   Queue abstractions
```

## 12. Runbooks

The deep operational docs live under `docs/`:
- `database_migrations.md` — alembic upgrade procedure, rollback rules
- `pgvector_hnsw_build_runbook.md` — index build/rebuild ops
- `release_readiness_runbook.md` — gate criteria for promoting a revision

## 13. What this document deliberately omits

- Per-tenant tuning knobs (in `Settings` and per-tenant overrides).
- Frontend internals (`web/`).
- The full set of audit logs / metric names — those evolve and live
  closer to the code that emits them.

If something material changes in the **shape** above (a new external
dependency, a new partitioning scheme, a new top-level surface), update
this doc in the same PR.
