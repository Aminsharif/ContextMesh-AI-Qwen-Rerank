import asyncio
import logging
import multiprocessing
import sys
import warnings
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse, urlunparse

# RQ (Redis Queue) uses multiprocessing.get_context('fork') which does not
# exist on Windows.  Monkey-patch before any module that may import RQ.
_original_get_context = multiprocessing.get_context

def _patched_get_context(method=None):
    if method == "fork" and "fork" not in multiprocessing.get_all_start_methods():
        return _original_get_context("spawn")
    return _original_get_context(method)

multiprocessing.get_context = _patched_get_context

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.api.v1 import auth as auth_router
from app.api.v1 import ingest as ingest_router
from app.api.v1 import langgraph_api as langgraph_router
from app.api.v1 import llm as llm_router
from app.api.v1 import retrieval as retrieval_router
from app.api.v1 import user as user_router
from app.api.v1 import vector as vector_router
from app.core.config import get_settings
from app.core.database import Base, engine
from app.core.exceptions import AppException
from app.core.logging import configure_logging
from app.middleware.request_logging import RequestLoggingMiddleware
from app.middleware.security_headers import OriginGuardMiddleware, SecurityHeadersMiddleware
from app.services import runtime_state_store
from app.utils.responses import error_response
from sqlalchemy.exc import MovedIn20Warning
from sqlalchemy import inspect


def _candidate_connection_uris(raw_uri: str, service: str) -> list[str]:
    if not raw_uri:
        return []
    candidates: list[str] = [raw_uri]
    parsed = urlparse(raw_uri)
    host = parsed.hostname or ""
    if service == "postgres" and host in {"postgres", "langgraph-postgres"}:
        for fallback_port in (5432, 5433):
            if parsed.port in (None, fallback_port):
                fallback_netloc = f"localhost:{fallback_port}"
                if parsed.username:
                    auth = parsed.username
                    if parsed.password:
                        auth = f"{auth}:{parsed.password}"
                    fallback_netloc = f"{auth}@{fallback_netloc}"
                fallback_uri = urlunparse(parsed._replace(netloc=fallback_netloc))
                if fallback_uri not in candidates:
                    candidates.append(fallback_uri)
    if service == "redis" and host in {"redis", "langgraph-redis"}:
        fallback_netloc = "localhost:6379"
        if parsed.username:
            auth = parsed.username
            if parsed.password:
                auth = f"{auth}:{parsed.password}"
            fallback_netloc = f"{auth}@{fallback_netloc}"
        fallback_uri = urlunparse(parsed._replace(netloc=fallback_netloc))
        if fallback_uri not in candidates:
            candidates.append(fallback_uri)
    return candidates


def create_app() -> FastAPI:
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    settings = get_settings()
    configure_logging()
    logger = logging.getLogger(__name__)
    runtime_state_store.ensure_runtime_backend_available()
    warnings.filterwarnings(
        "ignore",
        category=MovedIn20Warning,
        module="langchain_community.indexes._sql_record_manager",
    )

    langgraph_resources: dict[str, Any] = {}

    def log_schema_migration_state() -> None:
        try:
            inspector = inspect(engine)
            existing_tables = set(inspector.get_table_names())
        except Exception as exc:
            logger.warning(
                "schema.migration_check.unavailable error=%s "
                "hint='Verify DB connectivity and run Alembic migrations before app startup'",
                exc,
            )
            return

        expected_tables = {table.name for table in Base.metadata.sorted_tables}
        missing_tables = sorted(table for table in expected_tables if table not in existing_tables)
        if missing_tables:
            logger.warning(
                "schema.migrations_missing missing_tables=%s "
                "hint='Run Alembic migrations (e.g., alembic upgrade head) before app startup'",
                missing_tables,
            )
            return
        logger.info("schema.migration_check.ok")
    
    async def configure_langgraph_persistence() -> None:
        from app.agent.graph import graph as graph_module

        checkpointer = None
        store = None

        postgres_uri = settings.DATABASE_URL
        if isinstance(postgres_uri, str) and postgres_uri.startswith(("postgresql://", "postgres://")):
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

            for candidate_uri in _candidate_connection_uris(postgres_uri, "postgres"):
                try:
                    postgres_cm = AsyncPostgresSaver.from_conn_string(candidate_uri)
                    postgres_saver = await postgres_cm.__aenter__()
                    await postgres_saver.setup()
                    langgraph_resources["postgres_cm"] = postgres_cm
                    checkpointer = postgres_saver
                    logger.info("langgraph.postgres.ready uri=%s", candidate_uri)
                    break
                except Exception as exc:
                    logger.warning(
                        "langgraph.postgres.unavailable uri=%s error=%s "
                        "hint='Ensure LangGraph migrations are applied before startup'",
                        candidate_uri,
                        exc,
                    )

        redis_uri = settings.REDIS_URI if isinstance(settings.REDIS_URI, str) else None
        if settings.LANGGRAPH_REDIS_ENABLED:
            if not redis_uri or not redis_uri.startswith("redis://"):
                logger.warning("langgraph.redis.disabled reason=invalid_uri")
            else:
                from langgraph.checkpoint.redis.aio import AsyncRedisSaver
                from langgraph.store.redis.aio import AsyncRedisStore

                redis_candidates = _candidate_connection_uris(redis_uri, "redis")
                redis_ready_uri: str | None = None
                redis_checkpoint_ready = False
                for candidate_uri in redis_candidates:
                    try:
                        redis_store_cm = AsyncRedisStore.from_conn_string(candidate_uri)
                        redis_store = await redis_store_cm.__aenter__()
                        langgraph_resources["redis_store_cm"] = redis_store_cm
                        store = redis_store
                        redis_ready_uri = candidate_uri
                        logger.info("langgraph.redis.store_ready uri=%s", candidate_uri)
                        break
                    except Exception:
                        continue
                if redis_ready_uri is None:
                    logger.warning("langgraph.redis.store_unavailable uri=%s", redis_uri)

                redis_checkpoint_candidates = (
                    [redis_ready_uri] if redis_ready_uri else []
                ) + [uri for uri in redis_candidates if uri != redis_ready_uri]
                for candidate_uri in redis_checkpoint_candidates:
                    try:
                        redis_checkpoint_cm = AsyncRedisSaver.from_conn_string(candidate_uri)
                        redis_checkpoint = await redis_checkpoint_cm.__aenter__()
                        langgraph_resources["redis_checkpoint_cm"] = redis_checkpoint_cm
                        if checkpointer is None:
                            checkpointer = redis_checkpoint
                        redis_checkpoint_ready = True
                        logger.info("langgraph.redis.checkpoint_ready uri=%s", candidate_uri)
                        break
                    except Exception:
                        continue
                if not redis_checkpoint_ready:
                    logger.warning("langgraph.redis.checkpoint_unavailable uri=%s", redis_uri)
        elif redis_uri:
            logger.info("langgraph.redis.disabled")

        graph_module.configure_graph(checkpointer=checkpointer, store=store)

    async def close_langgraph_persistence() -> None:
        for key in ("redis_checkpoint_cm", "redis_store_cm", "postgres_cm"):
            resource_cm = langgraph_resources.pop(key, None)
            if resource_cm is None:
                continue
            await resource_cm.__aexit__(None, None, None)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        log_schema_migration_state()
        await configure_langgraph_persistence()
        try:
            yield
        finally:
            await close_langgraph_persistence()

    # L9: improve OpenAPI/Swagger surface.
    #  * `description` shows on the docs landing page so first-time
    #    integrators see something useful instead of "FastAPI".
    #  * `openapi_tags` orders the sidebar AND lets each tag describe
    #    its domain in one line — the auto-generated tag list otherwise
    #    presents them alphabetically with no context.
    #  * `version` is read by client codegen tools (`openapi-generator`).
    _OPENAPI_TAGS = [
        {"name": "auth", "description": "Login, register, refresh, password reset, email verification."},
        {"name": "user", "description": "Authenticated user profile, password change, admin user management."},
        {"name": "ingest", "description": "Document upload, URL ingestion, and indexing job status."},
        {"name": "retrieval", "description": "Search, hybrid retrieval, evaluation, and release-readiness reports."},
        {"name": "llm", "description": "Provider/model configuration, validation, and usage analytics (admin)."},
        {"name": "vector-stores", "description": "Vector backend health and active-revision management (admin)."},
        {"name": "langgraph-compatible", "description": "LangGraph-SDK-compatible thread + run streaming surface."},
        {"name": "operations", "description": "Health, readiness, and Prometheus metrics. Used by orchestrators."},
    ]
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.0",
        description=(
            "ContextMesh-AI HTTP API — multi-tenant RAG with hybrid retrieval "
            "(pgvector + BM25 + reranker), parent-child chunk hierarchy, and a "
            "LangGraph-compatible thread/run surface. All endpoints under "
            "/api/v1/* require a Bearer token from /api/v1/auth/login except "
            "where noted. Responses follow the `ResponseModel` envelope: "
            "`{success, message, data, meta, errors}`."
        ),
        openapi_tags=_OPENAPI_TAGS,
        lifespan=lifespan,
    )
    # CORS: derive origin allowlist from env (see Settings.cors_allowed_origins).
    # Methods + headers are explicit allowlists rather than `*` because:
    #  - `allow_methods=["*"]` advertises every HTTP verb in preflight,
    #    leaking surface area to attackers probing for misconfig.
    #  - `allow_headers=["*"]` accepts any custom header name; combined
    #    with `allow_credentials=True` this is the standard recipe for
    #    accidental CSRF-style cross-origin requests.
    # If you add a new endpoint that needs an unusual method or header
    # (e.g. PUT, X-Idempotency-Key), update the lists below explicitly.
    cors_origins = settings.cors_allowed_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "Origin",
            "X-Request-ID",
            "X-Requested-With",
            "X-Access-Token",
        ],
        max_age=600,
    )
    app.add_middleware(RequestLoggingMiddleware)
    if bool(getattr(settings, "ENTERPRISE_SECURITY_HEADERS_ENABLED", True)):
        app.add_middleware(SecurityHeadersMiddleware)
    # OriginGuardMiddleware runs after CORS preflight; it's a
    # defense-in-depth Origin check on state-changing methods. Gated
    # by env so a misconfig doesn't take an environment offline.
    if bool(getattr(settings, "ENTERPRISE_SECURITY_ORIGIN_GUARD_ENABLED", True)):
        app.add_middleware(OriginGuardMiddleware)

    app.include_router(auth_router.router, prefix=settings.AUTH_PREFIX, tags=["auth"])
    app.include_router(user_router.router, prefix=settings.USER_PREFIX, tags=["user"])
    app.include_router(ingest_router.router, prefix=f"{settings.API_V1_PREFIX}/ingest", tags=["ingest"])
    app.include_router(llm_router.router, prefix=f"{settings.API_V1_PREFIX}/llm", tags=["llm"])
    app.include_router(retrieval_router.router, prefix=f"{settings.API_V1_PREFIX}/retrieval", tags=["retrieval"])
    app.include_router(
        vector_router.router,
        prefix=f"{settings.API_V1_PREFIX}/vector-stores",
        tags=["vector-stores"],
    )
    app.include_router(
        langgraph_router.router,
        prefix=settings.API_V1_PREFIX,
        tags=["langgraph-compatible"],
    )
    app.include_router(langgraph_router.router, tags=["langgraph-compatible-legacy"])

    storage_root = Path(settings.FILE_UPLOAD_DIR or "storage")
    profile_dir = storage_root / "profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/profile", StaticFiles(directory=str(profile_dir)), name="profile")

    @app.exception_handler(AppException)
    async def app_exception_handler(request: Request, exc: AppException):
        logger.warning("app.exception path=%s status=%s code=%s", request.url.path, exc.status_code, exc.code)
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(exc.message, exc.code),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        logger.warning("app.validation_error path=%s errors=%s", request.url.path, exc.errors())
        return JSONResponse(
            status_code=422,
            content=error_response(f"Validation error: {exc.errors()}", "validation_error"),
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        logger.warning("app.http_error path=%s status=%s", request.url.path, exc.status_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(str(exc.detail), "http_error"),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("app.unhandled_error path=%s", request.url.path)
        return JSONResponse(
            status_code=500,
            content=error_response("Internal server error", "internal_error"),
        )
    
    @app.get("/")
    def root():
        return {"status": "ok", "name": settings.APP_NAME}

    @app.get("/metrics", tags=["operations"], include_in_schema=False)
    def metrics() -> "Response":  # type: ignore[name-defined]
        """Prometheus exposition.

        Scraped by Prometheus / k8s ServiceMonitor / VictoriaMetrics. Light
        enough to expose unauthenticated on private ingress; if you mount
        this on a public host, gate it behind your gateway's IP allowlist.
        """
        from fastapi import Response
        from app.core.metrics import render_metrics

        body, content_type = render_metrics()
        return Response(content=body, media_type=content_type)

    @app.get("/health", tags=["operations"])
    def health() -> dict[str, str]:
        """Liveness probe.

        Returns 200 when the process is alive and the event loop is responsive.
        Does NOT check downstream dependencies. Use `/ready` for that.

        Kubernetes / ECS / Nomad: wire this to `livenessProbe`.
        """
        return {"status": "ok"}

    @app.get("/ready", tags=["operations"])
    def ready() -> JSONResponse:
        """Readiness probe.

        Returns 200 only when ALL critical dependencies are reachable:
          - Postgres (the metadata DB and vector backend share an engine)
          - Redis IF runtime mode requires it
          - Active vector store backend

        Returns 503 + per-subsystem status JSON otherwise. Wire this to
        `readinessProbe` so traffic is held back during cold start or
        partial outage.
        """
        components: dict[str, dict[str, str]] = {}
        overall_ok = True

        # --- Postgres ---
        try:
            from sqlalchemy import text as _sql_text
            with engine.connect() as conn:
                conn.execute(_sql_text("SELECT 1"))
            components["database"] = {"status": "ok"}
        except Exception as exc:
            overall_ok = False
            components["database"] = {"status": "error", "error": type(exc).__name__}

        # --- Redis (only checked when production mode requires it) ---
        runtime_mode = (
            getattr(settings, "ENTERPRISE_RUNTIME_STATE_MODE", "best_effort") or "best_effort"
        ).strip().lower()
        redis_required = runtime_mode in {"redis_required", "strict", "production"}
        try:
            redis_client = runtime_state_store._get_redis()  # type: ignore[attr-defined]
            if redis_client is not None:
                components["redis"] = {"status": "ok"}
            else:
                components["redis"] = {"status": "unavailable"}
                if redis_required:
                    overall_ok = False
        except Exception as exc:
            components["redis"] = {"status": "error", "error": type(exc).__name__}
            if redis_required:
                overall_ok = False

        # --- Vector store ---
        # Use the existing `health_check()` on VectorRepository subclasses
        # so the check stays in sync with however each backend defines
        # "reachable". Failure to instantiate is itself a readiness failure.
        try:
            from app.repositories.vector_repository import create_vector_repository
            repo = create_vector_repository(settings)
            health = repo.health_check()
            if getattr(health, "healthy", False):
                components["vector_store"] = {"status": "ok", "provider": getattr(health, "provider", "unknown")}
            else:
                overall_ok = False
                components["vector_store"] = {"status": "error"}
        except Exception as exc:
            overall_ok = False
            components["vector_store"] = {"status": "error", "error": type(exc).__name__}

        return JSONResponse(
            status_code=200 if overall_ok else 503,
            content={
                "status": "ok" if overall_ok else "degraded",
                "components": components,
            },
        )

    return app


app = create_app()
