from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    APP_NAME: str = "KnowledgeAI"
    APP_ENVIRONMENT: str = "development"  # development | staging | production
    # R8: email-verification tokens expire after this many hours. Symmetric
    # with password-reset's 2h window (tokens that never expire are a
    # standing leak: a stale Sent folder becomes a permanent foothold).
    EMAIL_VERIFICATION_TOKEN_TTL_HOURS: int = 24
    # R9: absolute lifetime of a refresh-token chain. Each refresh issues a
    # new 7d token, but the issued_at on the FIRST login is stamped onto
    # every descendant; once `iat + REFRESH_TOKEN_CHAIN_MAX_DAYS` passes,
    # we refuse to refresh regardless of how recently the chain was used.
    # Without this, a stolen refresh token = persistent foothold.
    REFRESH_TOKEN_CHAIN_MAX_DAYS: int = 30
    # L3: per-device binding for refresh tokens. When enabled, each refresh
    # token is bound to a sha256(user_agent || normalized_ip) fingerprint
    # captured at first login; presenting the token from a different device
    # forces re-auth. Costs UX (a phone-then-laptop flow can't share a
    # refresh chain), so it's opt-in. Set true in environments that prize
    # session theft prevention over device-portability.
    REFRESH_TOKEN_DEVICE_BINDING_ENABLED: bool = False
    # If true, only the user_agent string is hashed (IP is excluded). Useful
    # for users on mobile networks where the IP changes frequently. The
    # tradeoff is a weaker bind — same browser = same fingerprint.
    REFRESH_TOKEN_DEVICE_BINDING_IGNORE_IP: bool = True
    # Comma-separated allowlist of origins for CORS. Empty in development
    # falls back to localhost defaults. Empty in production is a fatal
    # config error (see validator below) — we refuse to start with no
    # CORS allowlist rather than silently accept "*".
    ALLOWED_ORIGINS: str = ""
    API_V1_PREFIX: str = "/api/v1"
    AUTH_PREFIX: str = "/api/v1/auth"
    USER_PREFIX: str = "/api/v1/user"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    JWT_SECRET_KEY: str = Field(...)
    JWT_ALGORITHM: str = "HS256"
    ADMIN_SEED_EMAIL: str | None = None
    ADMIN_SEED_PASSWORD: str | None = None
    ADMIN_SEED_FULL_NAME: str | None = "Admin"
    DATABASE_URL: str = Field(...)
    LOG_LEVEL: str = "INFO"
    LOG_DIR: str = "logs"
    EXPOSE_INTERNAL_TOKENS: bool = False
    AUTO_CREATE_TABLES: bool = False
    VECTOR_STORE_PROVIDER: str = "pgvector"
    WEAVIATE_URL: str | None = None
    WEAVIATE_API_KEY: str | None = None
    WEAVIATE_INDEX_NAME: str | None = None
    PINECONE_API_KEY: str | None = None
    PINECONE_ENVIRONMENT: str | None = None
    PINECONE_INDEX_NAME: str | None = None
    PINECONE_NAMESPACE: str | None = None
    CHROMA_PERSIST_DIRECTORY: str | None = None
    CHROMA_COLLECTION_NAME: str | None = None
    QDRANT_URL: str | None = None
    QDRANT_API_KEY: str | None = None
    QDRANT_COLLECTION_NAME: str | None = None
    VECTOR_CHUNKS_SCAN_LIMIT: int = 100000
    PGVECTOR_CONNECTION_STRING: str | None = None
    PGVECTOR_COLLECTION_NAME: str | None = None
    RECORD_MANAGER_DB_URL: str | None = None
    FORCE_UPDATE: bool = False
    GROQ_API_KEY: str | None = None
    HF_TOKEN: str | None = None
    NEXT_PUBLIC_API_URL: str | None = None
    NEXT_PUBLIC_BASE_URL: str | None = None
    NEXT_PUBLIC_API_BASE_URL: str | None = None
    NEXT_PUBLIC_AUTH_API_BASE_URL: str | None = None
    NEXT_PUBLIC_APP_BASE_URL: str | None = None
    NEXT_PUBLIC_VERCEL_URL: str | None = None
    LANGSMITH_API_KEY: str | None = None
    LANGCHAIN_TRACING_V2: bool = False
    LANGCHAIN_PROJECT: str | None = None
    LANGCHAIN_API_KEY: str | None = None
    NEXT_PUBLIC_GOOGLE_AUTH_DISABLED: bool = False
    NEXT_PUBLIC_SUPABASE_ANON_KEY: str | None = None
    NEXT_PUBLIC_SUPABASE_URL: str | None = None
    SUPABASE_SERVICE_ROLE_KEY: str | None = None
    STRIPE_SECRET_KEY: str | None = None
    NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY: str | None = None
    STRIPE_WEBHOOK_SECRET: str | None = None
    REDIS_URI: str | None = None
    LANGGRAPH_REDIS_ENABLED: bool = False
    INDEXING_QUEUE_ENFORCE_DURABLE: bool = True
    INDEXING_QUEUE_DOCUMENT_REALTIME: str = "indexing:document:realtime"
    INDEXING_QUEUE_DOCUMENT_BATCH: str = "indexing:document:batch"
    INDEXING_QUEUE_URL: str = "indexing:url"
    INDEXING_QUEUE_DEFAULT_TIMEOUT_SECONDS: int = 1800
    INDEXING_QUEUE_RESULT_TTL_SECONDS: int = 86400
    INDEXING_QUEUE_FAILURE_TTL_SECONDS: int = 604800
    INDEXING_WORKER_LOCAL_FALLBACK: bool = True
    SECRET_KEY: str | None = None
    REFRESH_SECRET_KEY: str | None = None
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM_EMAIL: str | None = None
    SMTP_USE_TLS: bool = True
    FILE_UPLOAD_DIR: str | None = None
    FILE_UPLOAD_MAX_MB: int = 50
    INDEX_CHUNK_SIZE: int = 500
    INDEX_CHUNK_OVERLAP: int = 100
    PARENT_CHUNK_SIZE: int = 2500
    PARENT_CHUNK_OVERLAP: int = 200
    INDEXING_PROFILE_DEFAULT_VERSION: str = "v1"
    INDEXING_PROFILE_OVERRIDES_JSON: str | None = None
    INDEX_MAX_RETRIES: int = 3
    EXCEL_MAX_ROWS: int = 10000
    OPENAI_BASE_URL: str = "https://api.openai.com"
    ANTHROPIC_BASE_URL: str = "https://api.anthropic.com"
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com"
    HUGGINGFACE_BASE_URL: str = "https://huggingface.co"
    HUGGINGFACE_INFERENCE_BASE_URL: str = "https://api-inference.huggingface.co"
    GROQ_BASE_URL: str = "https://api.groq.com"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    COHERE_BASE_URL: str = "https://api.cohere.ai"
    MISTRAL_BASE_URL: str = "https://api.mistral.ai"
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DB_NAME: str | None = None
    DB_USER: str | None = None
    DEFAULT_POSTGRES_USER: str | None = None
    DEFAULT_POSTGRES_PASSWORD: str | None = None
    DB_PASSWORD: str | None = None
    DB_HOST: str | None = None
    DB_PORT: str | None = None
    DB_ECHO_SQL: bool = False
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 40
    DB_POOL_TIMEOUT_SECONDS: int = 30
    DB_POOL_RECYCLE_SECONDS: int = 1800
    DB_CONNECT_TIMEOUT_SECONDS: int = 10
    DB_STATEMENT_TIMEOUT_MS: int | None = None
    DB_APPLICATION_NAME: str = "knowledgeai"
    ALGORITHM: str | None = None
    API_KEY_ENCRYPTION_KEY: str = Field(
        ...,
        description=(
            "Base64-encoded 32-byte Fernet key for API key encryption. "
            "Generate with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        ),
    )
    ENTERPRISE_MULTI_TENANT_STRICT: bool = True
    ENTERPRISE_ENABLE_QUERY_OPTIMIZER: bool = True
    ENTERPRISE_MAX_QUERIES_PER_REQUEST: int = 6
    ENTERPRISE_MAX_EMBED_TOKENS_PER_JOB: int = 2_000_000
    ENTERPRISE_REALTIME_MAX_FILE_MB: int = 8
    ENTERPRISE_AUTO_PROMOTE_VALIDATED: bool = False
    ENTERPRISE_REQUIRE_EXPLICIT_PROMOTION: bool = True
    ENTERPRISE_JOB_LEASE_SECONDS: int = 300
    ENTERPRISE_JOB_HEARTBEAT_SECONDS: int = 30
    ENTERPRISE_QUERY_OPTIMIZER_ROUTING: bool = True
    PARSER_VERSION: str = "v1"
    METADATA_SCHEMA_VERSION: str = "v1"
    SPARSE_SCHEMA_VERSION: str = "v1"
    RETRIEVAL_POLICY_VERSION: str = "v1"
    ENTERPRISE_SCHEMA_EVOLUTION_POLICY: str = "backward_compatible_readers"
    ENTERPRISE_SCHEMA_MIGRATION_MODE: str = "version_aware_reindex"
    ENTERPRISE_QUERY_CACHE_ENABLED: bool = True
    ENTERPRISE_QUERY_CACHE_TTL_SECONDS: int = 120
    ENTERPRISE_RESULT_CACHE_TTL_SECONDS: int = 60
    ENTERPRISE_RETRIEVAL_POLICY_POST_FILTER_GUARD: bool = False
    ENTERPRISE_RUNTIME_STATE_MODE: str = "best_effort"
    ENTERPRISE_RUNTIME_CACHE_PREFIX: str = "contextmesh"
    ENTERPRISE_RUN_REGISTRY_TTL_SECONDS: int = 86400
    ENTERPRISE_CACHE_NAMESPACE_TTL_SECONDS: int = 2592000
    ENTERPRISE_ENABLE_LLM_ROUTER: bool = False
    ENTERPRISE_ENABLE_LLM_QUERY_EXPANSION: bool = False
    ENTERPRISE_AUX_LLM_TIMEOUT_SECONDS: int = 8
    ENTERPRISE_GENERATION_TIMEOUT_SECONDS: int = 35
    ENTERPRISE_RETRIEVAL_LATENCY_BUDGET_MS: int = 15000
    ENTERPRISE_MAX_QUERIES_FAST_PATH: int = 2
    ENTERPRISE_CONTEXT_DOCS: int = 6
    ENTERPRISE_CONTEXT_MAX_DOC_CHARS: int = 2000
    ENTERPRISE_CONTEXT_PACKING_STRATEGY: str = "section_stitch"
    ENTERPRISE_RERANK_ENABLED: bool = True
    ENTERPRISE_RERANK_EXECUTION_MODE: str = "local"
    ENTERPRISE_RERANK_SERVICE_URL: str | None = None
    ENTERPRISE_RERANK_SERVICE_TIMEOUT_MS: int = 1200
    ENTERPRISE_RERANK_CPU_MODE: str = "bypass"
    ENTERPRISE_RERANK_CPU_SCORE_THRESHOLD: float = 0.05
    ENTERPRISE_MAX_RERANK_DOCS: int = 40
    ENTERPRISE_MAX_RETRIEVAL_FANOUT: int = 64
    ENTERPRISE_REQUIRE_CITATIONS: bool = True
    ENTERPRISE_MIN_CITATIONS: int = 1
    ENTERPRISE_GROUNDEDNESS_MIN_TOKEN_OVERLAP: int = 2
    ENTERPRISE_EVAL_MIN_GROUNDEDNESS: float = 0.35
    ENTERPRISE_EVAL_MIN_SEMANTIC_GROUNDEDNESS: float = 0.45
    ENTERPRISE_EVAL_MIN_CITATION_COVERAGE: float = 1.0
    ENTERPRISE_EVAL_MIN_CITATION_PRECISION: float = 0.6
    ENTERPRISE_EVAL_MIN_CITATION_SUPPORT: float = 0.6
    ENTERPRISE_EVAL_MIN_RECALL_AT_K: float = 0.5
    ENTERPRISE_EVAL_MIN_MRR: float = 0.3
    ENTERPRISE_EVAL_MIN_NDCG: float = 0.45
    ENTERPRISE_EVAL_MIN_PASS_RATE: float = 0.85
    ENTERPRISE_EVAL_MAX_LOGS: int = 500
    ENTERPRISE_RETRIEVAL_MAX_CONCURRENCY: int = 8
    ENTERPRISE_RETRIEVAL_QUERY_TIMEOUT_SECONDS: float = 15.0
    ENTERPRISE_INGEST_MAX_CONCURRENT_JOBS_PER_TENANT: int = 4
    INDEXING_WORKER_LOCAL_FALLBACK: bool = False
    INDEX_BATCH_SIZE: int = 1000
    ENTERPRISE_LOAD_WINDOW_SECONDS: int = 300
    ENTERPRISE_LOAD_HIGH_QUERY_COUNT: int = 120
    ENTERPRISE_LOAD_HIGH_PENDING_JOBS: int = 20
    ENTERPRISE_LOAD_HIGH_RUNNING_JOBS: int = 8
    ENTERPRISE_SLO_MAX_DEGRADED_RATE: float = 0.2
    ENTERPRISE_SLO_MAX_DEFERRED_JOBS_PER_DAY: int = 200
    ENTERPRISE_SLO_MAX_QUEUE_BACKLOG: int = 20
    ENTERPRISE_SLO_MAX_FAILED_PROMOTIONS_PER_WINDOW: int = 5
    ENTERPRISE_SLO_ALERT_WINDOW_MINUTES: int = 60
    ENTERPRISE_SLO_P95_REGRESSION_PCT: float = 20.0
    ENTERPRISE_SECURITY_HEADERS_ENABLED: bool = True
    ENTERPRISE_SECURITY_HSTS_SECONDS: int = 31536000
    # When set, OVERRIDES the per-directive CSP in
    # app/middleware/security_headers.py verbatim. Use to add an asset
    # CDN or relax/tighten policy without a code change.
    ENTERPRISE_SECURITY_CSP_POLICY: str | None = None
    # OriginGuardMiddleware: defense-in-depth Origin check on
    # POST/PUT/PATCH/DELETE. Off-switch for environments behind an edge
    # gateway that already enforces this.
    ENTERPRISE_SECURITY_ORIGIN_GUARD_ENABLED: bool = True
    ENTERPRISE_RELEASE_MIN_EVAL_CASES: int = 50
    ENTERPRISE_RELEASE_REQUIRE_SECURITY_HEADERS: bool = True
    ENTERPRISE_RELEASE_MAX_P95_LATENCY_MS: int | None = None
    ENTERPRISE_HOT_STORAGE_RETENTION_DAYS: int = 30
    ENTERPRISE_WARM_STORAGE_RETENTION_DAYS: int = 90
    ENTERPRISE_COLD_STORAGE_RETENTION_DAYS: int = 365
    ENTERPRISE_TENANT_MAX_STORAGE_MB: int = 2048
    ENTERPRISE_TENANT_MAX_MONTHLY_INGEST_TOKENS: int = 40_000_000
    ENTERPRISE_TENANT_MAX_DAILY_QUERIES: int = 50_000
    ENTERPRISE_TENANT_MAX_DAILY_RERANK_DOCS: int = 20000
    ENTERPRISE_TENANT_MAX_DAILY_MODEL_TOKENS: int = 3_000_000
    RETRIEVAL_AUDIT_HOT_RETENTION_DAYS: int = 30
    RETRIEVAL_AUDIT_WARM_RETENTION_DAYS: int = 90
    RETRIEVAL_AUDIT_COLD_RETENTION_DAYS: int = 365
    THREAD_PERSIST_GRAPH_STATE: bool = True
    THREAD_STATE_MANIFEST_RETENTION_DAYS: int = 30
    ENTERPRISE_RETRIEVAL_REQUIRE_HEALTHY_BACKEND: bool = True
    ENTERPRISE_SEMANTIC_CACHE_ENABLED: bool = True
    ENTERPRISE_SEMANTIC_CACHE_THRESHOLD: float = 0.95
    # Default per-request timeout for LLM calls, in seconds. Applied via
    # provider modules (app/agent/providers/*.py). 30s is generous enough
    # for slow streaming generations and short enough that a hung remote
    # endpoint doesn't pin a FastAPI thread for minutes.
    LLM_REQUEST_TIMEOUT_SECONDS: float = 30.0
    # Retries are bounded — `tenacity`-style would be nicer but most
    # LangChain providers expose `max_retries` directly. 2 = one retry on
    # 5xx/network errors, then surface to the caller.
    LLM_MAX_RETRIES: int = 2
    # Embedding-call timeout. Tighter because each call is a single
    # round-trip; we'd rather fail fast and let the caller batch-retry
    # than block ingest on a wedged provider.
    EMBEDDING_REQUEST_TIMEOUT_SECONDS: float = 10.0
    # M10: when true, the worker uses `build_hierarchy()` to produce one
    # parent_node per detected leaf section instead of the fixed-size
    # parent splitter. ON by default — section-aligned parents materially
    # improve "list every X" / "give me all Y" recall on sectioned docs
    # (CVs, RFPs, manuals, papers) because the matching parent's body
    # carries the FULL section content rather than a 2600-char window
    # that may slice through the list. Falls back to the splitter
    # automatically when section detection finds no leaves, so unstructured
    # corpora still index. Flipping this requires re-ingesting documents
    # — parent boundaries change, so existing parent_nodes/child_nodes
    # rows tied to old splitter offsets are stale.
    ENTERPRISE_HIERARCHY_BUILDER_ENABLED: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def validate_required_production_secrets(self) -> "Settings":
        missing_vars: list[str] = []
        if not (self.JWT_SECRET_KEY or "").strip():
            missing_vars.append("JWT_SECRET_KEY")
        if not (self.DATABASE_URL or "").strip():
            missing_vars.append("DATABASE_URL")
        if not (self.API_KEY_ENCRYPTION_KEY or "").strip():
            missing_vars.append("API_KEY_ENCRYPTION_KEY")
        if missing_vars:
            vars_text = ", ".join(missing_vars)
            raise ValueError(
                "Missing required environment variable(s): "
                f"{vars_text}. Set these in your deployment environment or .env before starting the app."
            )

        # Production-mode weak-secret detection. Refuses to boot when known
        # weak/default values are in use — these are the values that have
        # leaked into compose files and dev .envs in this codebase before
        # (POSTGRES_PASSWORD=postgres, DB password 123456, ADMIN_SEED_PASSWORD
        # left at the example value, JWT secrets shorter than 32 chars).
        # Outside production (development/staging) we don't fail; the goal
        # is to catch pre-deploy mistakes, not block local dev.
        env = (self.APP_ENVIRONMENT or "development").strip().lower()
        if env == "production":
            errors = _detect_weak_secrets(self)
            # R10: in a multi-worker production deploy (gunicorn/uvicorn
            # workers > 1), the per-process `_LOCAL_*` fallback caches in
            # `app.services.runtime_state_store` desync — Process A
            # caches a result, Process B doesn't see it, run-cancel
            # signals get dropped on the floor. The only correct
            # production posture is `redis_required` (or stricter), and
            # that requires REDIS_URI to actually be set.
            mode = (self.ENTERPRISE_RUNTIME_STATE_MODE or "best_effort").strip().lower()
            if mode not in {"redis_required", "strict", "production"}:
                errors.append(
                    "ENTERPRISE_RUNTIME_STATE_MODE is "
                    f"'{self.ENTERPRISE_RUNTIME_STATE_MODE}' but must be "
                    "'redis_required' (or 'strict'/'production') in "
                    "production. The per-process local-cache fallback is "
                    "unsafe with multiple workers — runs cancel/cache "
                    "state would desync."
                )
            if not (self.REDIS_URI or "").strip():
                errors.append(
                    "REDIS_URI is required in production "
                    "(ENTERPRISE_RUNTIME_STATE_MODE relies on it for "
                    "shared cache and run state)."
                )
            # CORS: production must explicitly enumerate origins. We refuse
            # to start when the allowlist is empty OR is localhost-only
            # (the .env.example default) — both are red flags that the
            # operator hasn't configured CORS for the deployment.
            origins = self.cors_allowed_origins()
            non_local = [
                o for o in origins
                if not (o.startswith("http://localhost") or o.startswith("http://127."))
            ]
            if not origins:
                errors.append(
                    "ALLOWED_ORIGINS is empty. Set a comma-separated "
                    "list of trusted frontend origins (e.g. "
                    "https://app.example.com,https://admin.example.com)."
                )
            elif not non_local:
                errors.append(
                    "ALLOWED_ORIGINS / NEXT_PUBLIC_*_URL resolve only to "
                    "localhost. In production the allowlist must contain "
                    "at least one non-localhost origin (typically https://...)."
                )
            if errors:
                bullets = "\n  - ".join(errors)
                raise ValueError(
                    "Refusing to start with weak/missing config while "
                    f"APP_ENVIRONMENT=production:\n  - {bullets}\n"
                    "Rotate these values before deploying. See .env.example "
                    "for generation instructions."
                )
        return self

    def cors_allowed_origins(self) -> list[str]:
        """Resolve the CORS allowlist for the current environment.

        Production: ONLY the explicit ALLOWED_ORIGINS env var (comma-separated)
        plus any NEXT_PUBLIC_*_URL fields that are set. No localhost defaults.

        Development/staging: same as above plus localhost on common ports.
        """
        explicit = [
            origin.strip()
            for origin in (self.ALLOWED_ORIGINS or "").split(",")
            if origin.strip()
        ]
        # NEXT_PUBLIC_* URLs are usually set by the deployment to the
        # canonical frontend host; they're a useful fallback in prod when
        # ALLOWED_ORIGINS is just a single value.
        for url in (self.NEXT_PUBLIC_APP_BASE_URL, self.NEXT_PUBLIC_BASE_URL):
            if url and url.strip() and url.strip() not in explicit:
                explicit.append(url.strip())
        env = (self.APP_ENVIRONMENT or "development").strip().lower()
        if env in {"development", "staging"}:
            for default in ("http://localhost:3000", "http://127.0.0.1:3000"):
                if default not in explicit:
                    explicit.append(default)
        return explicit


# ---------------------------------------------------------------------------
# Weak-secret detection helpers
# ---------------------------------------------------------------------------

# Known-weak passwords / secrets we have seen committed in this repo's
# history or templates. These are tested as plain-substring matches against
# DATABASE_URL / PGVECTOR_CONNECTION_STRING and exact matches for the rest.
_WEAK_DB_PASSWORD_NEEDLES = (
    ":postgres@",           # docker-compose.yaml default
    ":123456@",             # dev .env we saw in this repo
    ":password@",
    ":admin@",
    ":root@",
    ":changeme@",
    ":test@",
)
_WEAK_ADMIN_PASSWORDS = {
    "Admin@12345",          # the .env.example template default
    "admin",
    "password",
    "changeme",
    "Password123",
}
_WEAK_JWT_SECRETS = {
    "your-jwt-key",
    "your-refresh-key",
    "secret",
    "changeme",
}
# Minimum bytes of entropy we accept for signing keys in production. 32 bytes
# of urlsafe-base64 = ~43 chars. A token shorter than this is almost certainly
# a placeholder.
_MIN_SIGNING_KEY_LEN = 32


def _detect_weak_secrets(s: "Settings") -> list[str]:
    errors: list[str] = []

    db_url = (s.DATABASE_URL or "")
    if any(needle in db_url for needle in _WEAK_DB_PASSWORD_NEEDLES):
        errors.append(
            "DATABASE_URL contains a known weak password "
            "(e.g. 'postgres', '123456', 'password'). Rotate it."
        )
    pg_url = (s.PGVECTOR_CONNECTION_STRING or "")
    if pg_url and any(needle in pg_url for needle in _WEAK_DB_PASSWORD_NEEDLES):
        errors.append(
            "PGVECTOR_CONNECTION_STRING contains a known weak password. Rotate it."
        )

    if (s.JWT_SECRET_KEY or "").strip() in _WEAK_JWT_SECRETS:
        errors.append("JWT_SECRET_KEY is a known placeholder value.")
    if len((s.JWT_SECRET_KEY or "").strip()) < _MIN_SIGNING_KEY_LEN:
        errors.append(
            f"JWT_SECRET_KEY is shorter than {_MIN_SIGNING_KEY_LEN} chars; "
            "use `python -c \"from secrets import token_urlsafe; print(token_urlsafe(48))\"`."
        )

    refresh = (s.REFRESH_SECRET_KEY or "").strip()
    if refresh and refresh in _WEAK_JWT_SECRETS:
        errors.append("REFRESH_SECRET_KEY is a known placeholder value.")
    if refresh and len(refresh) < _MIN_SIGNING_KEY_LEN:
        errors.append(
            f"REFRESH_SECRET_KEY is shorter than {_MIN_SIGNING_KEY_LEN} chars."
        )
    if refresh and refresh == (s.JWT_SECRET_KEY or "").strip():
        errors.append(
            "REFRESH_SECRET_KEY must be different from JWT_SECRET_KEY "
            "(separate keys limit blast radius if one leaks)."
        )

    admin_pwd = (s.ADMIN_SEED_PASSWORD or "").strip()
    if admin_pwd and admin_pwd in _WEAK_ADMIN_PASSWORDS:
        errors.append(
            "ADMIN_SEED_PASSWORD is a known weak/template value "
            "(e.g. 'Admin@12345'). Rotate it before first boot."
        )

    return errors


@lru_cache
def get_settings() -> Settings:
    return Settings()
