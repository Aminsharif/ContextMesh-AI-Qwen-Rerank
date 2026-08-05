from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import math
from threading import Lock
from typing import Any
from uuid import uuid4

from langchain_core.documents import Document
from langchain_core.messages import AIMessage
from redis import Redis

from app.core.config import get_settings
from app.core.exceptions import AppException


logger = logging.getLogger(__name__)

_REDIS_CLIENT: Redis | None = None
_REDIS_URI: str | None = None
_REDIS_LOCK = Lock()

# R10: simple circuit-breaker around Redis connection attempts. When Redis
# is down, the prior code would re-attempt `Redis.from_url(...).ping()` on
# every call (one per cache lookup, one per run-status read) and log a
# fresh traceback each time. At any non-trivial QPS this floods stderr
# and burns latency reconnecting. Strategy:
#   * On a successful `_get_redis()`, reset the breaker.
#   * On failure, suppress further connection attempts for
#     `_REDIS_BREAKER_COOLDOWN_S` and log only the FIRST failure inside
#     each cooldown window (subsequent failures in the same window are
#     silent — the WARNING already told the operator "Redis is down").
#   * After the cooldown elapses, the next call retries; success closes
#     the breaker, failure restarts the window.
_REDIS_BREAKER_COOLDOWN_S = 30.0
_REDIS_BREAKER_OPEN_UNTIL: float = 0.0
_REDIS_BREAKER_LOGGED_AT: float = 0.0

_INSTANCE_ID = f"api:{uuid4().hex}"

_LOCAL_QUERY_CACHE: dict[str, tuple[float, list[Document]]] = {}
_LOCAL_RESULT_CACHE: dict[str, tuple[float, AIMessage]] = {}
_LOCAL_SEMANTIC_CACHE: dict[str, tuple[float, list[float], AIMessage]] = {}
_LOCAL_TENANT_NAMESPACES: dict[str, int] = {}
_LOCAL_RUNS: dict[str, dict[str, Any]] = {}
_LOCAL_THREAD_RUNS: dict[str, set[str]] = {}
_LOCAL_CANCEL_EVENTS: dict[str, asyncio.Event] = {}


def _runtime_mode() -> str:
    settings = get_settings()
    return str(getattr(settings, "ENTERPRISE_RUNTIME_STATE_MODE", "best_effort") or "best_effort").strip().lower()


def _runtime_requires_redis() -> bool:
    return _runtime_mode() in {"redis_required", "strict", "production"}


def _runtime_prefix() -> str:
    settings = get_settings()
    return str(getattr(settings, "ENTERPRISE_RUNTIME_CACHE_PREFIX", "contextmesh") or "contextmesh").strip()


def _run_ttl_seconds() -> int:
    settings = get_settings()
    return max(60, int(getattr(settings, "ENTERPRISE_RUN_REGISTRY_TTL_SECONDS", 86400) or 86400))


def _namespace_ttl_seconds() -> int:
    settings = get_settings()
    return max(300, int(getattr(settings, "ENTERPRISE_CACHE_NAMESPACE_TTL_SECONDS", 2592000) or 2592000))


def _runtime_key(kind: str, token: str) -> str:
    return f"{_runtime_prefix()}:{kind}:{token}"


def _safe_token(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, default=str, separators=(",", ":"))


def _json_loads(raw: Any) -> Any:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _get_redis() -> Redis | None:
    global _REDIS_CLIENT, _REDIS_URI, _REDIS_BREAKER_OPEN_UNTIL, _REDIS_BREAKER_LOGGED_AT
    settings = get_settings()
    redis_uri = str(getattr(settings, "REDIS_URI", "") or "").strip()
    if not redis_uri:
        return None
    with _REDIS_LOCK:
        if _REDIS_CLIENT is not None and _REDIS_URI == redis_uri:
            return _REDIS_CLIENT
        # R10: breaker open -> skip the connect attempt entirely. Returning
        # None here lets callers fall back (in best_effort mode) or raise
        # a clean AppException (in redis_required mode), without paying the
        # round-trip latency or spamming logs while Redis is down.
        now = time.time()
        if now < _REDIS_BREAKER_OPEN_UNTIL:
            return None
        try:
            client = Redis.from_url(redis_uri)
            client.ping()
            _REDIS_CLIENT = client
            _REDIS_URI = redis_uri
            _REDIS_BREAKER_OPEN_UNTIL = 0.0
            _REDIS_BREAKER_LOGGED_AT = 0.0
            return _REDIS_CLIENT
        except Exception:
            # Open the breaker for the cooldown window. Log the first
            # failure of this outage at WARNING; suppress chatter on
            # subsequent failures within the same window.
            should_log = (now - _REDIS_BREAKER_LOGGED_AT) >= _REDIS_BREAKER_COOLDOWN_S
            _REDIS_BREAKER_OPEN_UNTIL = now + _REDIS_BREAKER_COOLDOWN_S
            if should_log:
                _REDIS_BREAKER_LOGGED_AT = now
                logger.warning(
                    "runtime.redis.unavailable cooldown_s=%s "
                    "(suppressing further failure logs until breaker re-tests)",
                    _REDIS_BREAKER_COOLDOWN_S,
                    exc_info=True,
                )
            _REDIS_CLIENT = None
            _REDIS_URI = redis_uri
            return None


def _require_redis() -> Redis:
    redis = _get_redis()
    if redis is not None:
        return redis
    raise AppException(
        "Redis runtime backend is required but unavailable",
        500,
        "runtime_redis_unavailable",
    )


def ensure_runtime_backend_available() -> None:
    if not _runtime_requires_redis():
        return
    settings = get_settings()
    redis_uri = str(getattr(settings, "REDIS_URI", "") or "").strip()
    if not redis_uri:
        raise AppException(
            "ENTERPRISE_RUNTIME_STATE_MODE requires REDIS_URI",
            500,
            "runtime_redis_not_configured",
        )
    _require_redis()


def _serialize_docs(docs: list[Document]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for item in docs:
        payload.append(
            {
                "page_content": str(getattr(item, "page_content", "") or ""),
                "metadata": dict(getattr(item, "metadata", {}) or {}),
                "id": str(getattr(item, "id", "") or ""),
            }
        )
    return payload


def _deserialize_docs(payload: Any) -> list[Document]:
    if not isinstance(payload, list):
        return []
    docs: list[Document] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        docs.append(
            Document(
                page_content=str(item.get("page_content") or ""),
                metadata=dict(item.get("metadata") or {}),
                id=(str(item.get("id")) if item.get("id") else None),
            )
        )
    return docs


def _serialize_message(message: AIMessage) -> dict[str, Any]:
    return {
        "content": message.content,
        "additional_kwargs": dict(getattr(message, "additional_kwargs", {}) or {}),
        "response_metadata": dict(getattr(message, "response_metadata", {}) or {}),
        "id": getattr(message, "id", None),
        "name": getattr(message, "name", None),
        "tool_calls": list(getattr(message, "tool_calls", []) or []),
        "invalid_tool_calls": list(getattr(message, "invalid_tool_calls", []) or []),
    }


def _deserialize_message(payload: Any) -> AIMessage | None:
    if not isinstance(payload, dict):
        return None
    kwargs: dict[str, Any] = {
        "content": payload.get("content") or "",
    }
    for key in ("additional_kwargs", "response_metadata", "id", "name", "tool_calls", "invalid_tool_calls"):
        if key in payload and payload.get(key) is not None:
            kwargs[key] = payload.get(key)
    try:
        return AIMessage(**kwargs)
    except Exception:
        return AIMessage(content=str(payload.get("content") or ""))


def register_local_cancel_event(run_id: str, event: asyncio.Event) -> None:
    _LOCAL_CANCEL_EVENTS[str(run_id)] = event


def unregister_local_cancel_event(run_id: str) -> None:
    _LOCAL_CANCEL_EVENTS.pop(str(run_id), None)


def _set_local_run_payload(run_id: str, payload: dict[str, Any]) -> None:
    _LOCAL_RUNS[str(run_id)] = payload
    thread_id = str(payload.get("thread_id") or "")
    if thread_id:
        _LOCAL_THREAD_RUNS.setdefault(thread_id, set()).add(str(run_id))


def register_run(thread_id: str, run_id: str, status: str = "running") -> None:
    now = int(time.time())
    payload = {
        "thread_id": str(thread_id),
        "run_id": str(run_id),
        "status": str(status),
        "cancel_requested": False,
        "owner_instance_id": _INSTANCE_ID,
        "created_at_epoch": now,
        "updated_at_epoch": now,
    }
    _set_local_run_payload(run_id, payload)
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return
    ttl = _run_ttl_seconds()
    run_key = _runtime_key("run", str(run_id))
    thread_runs_key = _runtime_key("thread_runs", str(thread_id))
    try:
        redis.setex(run_key, ttl, _json_dumps(payload))
        redis.sadd(thread_runs_key, str(run_id))
        redis.expire(thread_runs_key, ttl)
    except Exception:
        logger.warning("runtime.run.register_failed run_id=%s thread_id=%s", run_id, thread_id, exc_info=True)


def mark_run_status(run_id: str, status: str) -> None:
    rid = str(run_id)
    now = int(time.time())
    local_payload = dict(_LOCAL_RUNS.get(rid) or {})
    if local_payload:
        local_payload["status"] = str(status)
        local_payload["updated_at_epoch"] = now
        _LOCAL_RUNS[rid] = local_payload
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return
    run_key = _runtime_key("run", rid)
    ttl = _run_ttl_seconds()
    payload = _json_loads(redis.get(run_key))
    if not isinstance(payload, dict):
        payload = local_payload if isinstance(local_payload, dict) else {"run_id": rid}
    payload["status"] = str(status)
    payload["updated_at_epoch"] = now
    try:
        redis.setex(run_key, ttl, _json_dumps(payload))
    except Exception:
        logger.warning("runtime.run.mark_status_failed run_id=%s status=%s", run_id, status, exc_info=True)


def request_run_cancel(thread_id: str, run_id: str) -> bool:
    rid = str(run_id)
    tid = str(thread_id)
    now = int(time.time())
    event = _LOCAL_CANCEL_EVENTS.get(rid)
    if isinstance(event, asyncio.Event):
        event.set()
    local_payload = dict(_LOCAL_RUNS.get(rid) or {})
    if local_payload and str(local_payload.get("thread_id") or "") not in {"", tid}:
        return False
    if not local_payload:
        local_payload = {"thread_id": tid, "run_id": rid, "owner_instance_id": _INSTANCE_ID}
    local_payload["thread_id"] = tid
    local_payload["status"] = "cancelled"
    local_payload["cancel_requested"] = True
    local_payload["updated_at_epoch"] = now
    local_payload.setdefault("created_at_epoch", now)
    _set_local_run_payload(rid, local_payload)
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return True
    run_key = _runtime_key("run", rid)
    cancel_key = _runtime_key("run_cancel", rid)
    thread_runs_key = _runtime_key("thread_runs", tid)
    ttl = _run_ttl_seconds()
    try:
        payload = _json_loads(redis.get(run_key))
        if isinstance(payload, dict):
            existing_thread = str(payload.get("thread_id") or "")
            if existing_thread and existing_thread != tid:
                return False
            payload.update(local_payload)
            local_payload = payload
        redis.setex(run_key, ttl, _json_dumps(local_payload))
        redis.setex(cancel_key, ttl, "1")
        redis.sadd(thread_runs_key, rid)
        redis.expire(thread_runs_key, ttl)
        return True
    except Exception:
        logger.warning("runtime.run.cancel_failed run_id=%s thread_id=%s", run_id, thread_id, exc_info=True)
        return True


def is_run_cancel_requested(run_id: str) -> bool:
    rid = str(run_id)
    event = _LOCAL_CANCEL_EVENTS.get(rid)
    if isinstance(event, asyncio.Event) and event.is_set():
        return True
    if not _runtime_requires_redis():
        local_payload = _LOCAL_RUNS.get(rid)
        if isinstance(local_payload, dict) and bool(local_payload.get("cancel_requested")):
            return True
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return False
    cancel_key = _runtime_key("run_cancel", rid)
    run_key = _runtime_key("run", rid)
    try:
        if redis.exists(cancel_key):
            return True
        payload = _json_loads(redis.get(run_key))
        return bool(isinstance(payload, dict) and payload.get("cancel_requested"))
    except Exception:
        logger.warning("runtime.run.cancel_read_failed run_id=%s", run_id, exc_info=True)
        return False


def clear_thread_runs(thread_id: str) -> None:
    tid = str(thread_id)
    run_ids = _LOCAL_THREAD_RUNS.pop(tid, set())
    for rid in run_ids:
        _LOCAL_RUNS.pop(rid, None)
        _LOCAL_CANCEL_EVENTS.pop(rid, None)
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return
    thread_runs_key = _runtime_key("thread_runs", tid)
    try:
        raw_run_ids = redis.smembers(thread_runs_key) or set()
        keys_to_delete = [thread_runs_key]
        for rid_raw in raw_run_ids:
            rid = rid_raw.decode("utf-8", errors="replace") if isinstance(rid_raw, bytes) else str(rid_raw)
            keys_to_delete.append(_runtime_key("run", rid))
            keys_to_delete.append(_runtime_key("run_cancel", rid))
        if keys_to_delete:
            redis.delete(*keys_to_delete)
    except Exception:
        logger.warning("runtime.run.clear_thread_failed thread_id=%s", thread_id, exc_info=True)


def get_tenant_cache_namespace(tenant_id: str) -> int:
    tenant = str(tenant_id or "")
    if not tenant:
        return 1
    if tenant not in _LOCAL_TENANT_NAMESPACES:
        _LOCAL_TENANT_NAMESPACES[tenant] = 1
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return _LOCAL_TENANT_NAMESPACES[tenant]
    key = _runtime_key("cache_ns", tenant)
    ttl = _namespace_ttl_seconds()
    try:
        value = redis.get(key)
        if value is None:
            redis.setex(key, ttl, "1")
            _LOCAL_TENANT_NAMESPACES[tenant] = 1
            return 1
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        parsed = int(str(value or "1"))
        _LOCAL_TENANT_NAMESPACES[tenant] = max(1, parsed)
        return _LOCAL_TENANT_NAMESPACES[tenant]
    except Exception:
        logger.warning("runtime.cache_ns.read_failed tenant_id=%s", tenant_id, exc_info=True)
        return _LOCAL_TENANT_NAMESPACES[tenant]


def bump_tenant_cache_namespace(tenant_id: str, reason: str = "revision_change", document_id: str | None = None) -> int:
    tenant = str(tenant_id or "")
    if not tenant:
        return 1
    next_value = int(_LOCAL_TENANT_NAMESPACES.get(tenant, 1)) + 1
    _LOCAL_TENANT_NAMESPACES[tenant] = next_value
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is not None:
        key = _runtime_key("cache_ns", tenant)
        ttl = _namespace_ttl_seconds()
        try:
            next_value = int(redis.incr(key))
            redis.expire(key, ttl)
            _LOCAL_TENANT_NAMESPACES[tenant] = next_value
        except Exception:
            logger.warning("runtime.cache_ns.bump_failed tenant_id=%s", tenant_id, exc_info=True)
    logger.info(
        "runtime.cache_ns.bump tenant_id=%s namespace=%s reason=%s document_id=%s",
        tenant,
        _LOCAL_TENANT_NAMESPACES[tenant],
        str(reason or "revision_change"),
        str(document_id or ""),
    )
    return _LOCAL_TENANT_NAMESPACES[tenant]


def _cache_key(kind: str, cache_key: str) -> str:
    return _runtime_key(kind, _safe_token(cache_key))


def get_query_cache(cache_key: str) -> list[Document] | None:
    use_local_cache = not _runtime_requires_redis()
    if use_local_cache:
        now = time.time()
        local = _LOCAL_QUERY_CACHE.get(cache_key)
        if local:
            expires_at, docs = local
            if expires_at > now:
                return list(docs)
            _LOCAL_QUERY_CACHE.pop(cache_key, None)
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return None
    key = _cache_key("query_cache", cache_key)
    try:
        payload = _json_loads(redis.get(key))
        docs = _deserialize_docs(payload.get("docs") if isinstance(payload, dict) else None)
        return docs if docs else None
    except Exception:
        logger.warning("runtime.query_cache.read_failed", exc_info=True)
        return None


def set_query_cache(cache_key: str, docs: list[Document], ttl_seconds: int) -> None:
    ttl = max(1, int(ttl_seconds or 0))
    if ttl <= 0:
        return
    if not _runtime_requires_redis():
        expires_at = time.time() + ttl
        _LOCAL_QUERY_CACHE[cache_key] = (expires_at, list(docs))
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return
    key = _cache_key("query_cache", cache_key)
    payload = {"docs": _serialize_docs(docs), "ttl_seconds": ttl, "created_at_epoch": int(time.time())}
    try:
        redis.setex(key, ttl, _json_dumps(payload))
        logger.debug("runtime.query_cache.set key=%s ttl=%s", key, ttl)
    except Exception:
        logger.warning("runtime.query_cache.write_failed", exc_info=True)


def get_result_cache(cache_key: str) -> AIMessage | None:
    use_local_cache = not _runtime_requires_redis()
    if use_local_cache:
        now = time.time()
        local = _LOCAL_RESULT_CACHE.get(cache_key)
        if local:
            expires_at, message = local
            if expires_at > now:
                return message
            _LOCAL_RESULT_CACHE.pop(cache_key, None)
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return None
    key = _cache_key("result_cache", cache_key)
    try:
        payload = _json_loads(redis.get(key))
        if not isinstance(payload, dict):
            return None
        return _deserialize_message(payload.get("message"))
    except Exception:
        logger.warning("runtime.result_cache.read_failed", exc_info=True)
        return None


def set_result_cache(cache_key: str, message: AIMessage, ttl_seconds: int) -> None:
    ttl = max(1, int(ttl_seconds or 0))
    if ttl <= 0:
        return
    if not _runtime_requires_redis():
        expires_at = time.time() + ttl
        _LOCAL_RESULT_CACHE[cache_key] = (expires_at, message)
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return
    key = _cache_key("result_cache", cache_key)
    payload = {"message": _serialize_message(message), "ttl_seconds": ttl, "created_at_epoch": int(time.time())}
    try:
        redis.setex(key, ttl, _json_dumps(payload))
        logger.debug("runtime.result_cache.set key=%s ttl=%s", key, ttl)
    except Exception:
        logger.warning("runtime.result_cache.write_failed", exc_info=True)


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot_product / (norm_a * norm_b)


def get_semantic_result_cache(tenant_ns: str, embedding: list[float], threshold: float = 0.95) -> AIMessage | None:
    now = time.time()
    best_score = 0.0
    best_message: AIMessage | None = None
    
    use_local_cache = not _runtime_requires_redis()
    
    if use_local_cache:
        # Evaluate exclusively over local memory
        keys_to_delete = []
        for key, (expires_at, cached_emb, message) in _LOCAL_SEMANTIC_CACHE.items():
            if expires_at <= now:
                keys_to_delete.append(key)
                continue
            if not key.startswith(f"sem:{tenant_ns}:"):
                continue
            score = _cosine_similarity(embedding, cached_emb)
            if score >= threshold and score > best_score:
                best_score = score
                best_message = message
        
        for k in keys_to_delete:
            _LOCAL_SEMANTIC_CACHE.pop(k, None)
            
        return best_message

    # Evaluate over distributed Redis Map
    redis = _get_redis()
    if redis is None:
        return None
        
    namespace_key = _runtime_key("semantic_cache", tenant_ns)
    try:
        # Load the whole namespace hash. At 200 items this is extremely small computationally.
        all_cached = redis.hgetall(namespace_key)
        if not all_cached:
            return None
            
        keys_to_delete = []
        for raw_key, raw_val in all_cached.items():
            try:
                payload = _json_loads(raw_val)
                if not isinstance(payload, dict):
                    continue
                expires_at = float(payload.get("expires_at", 0))
                if expires_at <= now:
                    keys_to_delete.append(raw_key)
                    continue
                cached_emb = payload.get("embedding", [])
                score = _cosine_similarity(embedding, cached_emb)
                if score >= threshold and score > best_score:
                    best_score = score
                    best_message = _deserialize_message(payload.get("message"))
            except Exception:
                continue
                
        if keys_to_delete:
            redis.hdel(namespace_key, *keys_to_delete)
            
        return best_message
    except Exception:
        logger.warning("runtime.semantic_cache.read_failed", exc_info=True)
        return None


def set_semantic_result_cache(tenant_ns: str, query_text: str, embedding: list[float], message: AIMessage, ttl_seconds: int) -> None:
    ttl = max(1, int(ttl_seconds or 0))
    if ttl <= 0:
        return
    
    unique_key = _safe_token(str(query_text))
    full_key = f"sem:{tenant_ns}:{unique_key}"
    expires_at = time.time() + ttl
    
    if not _runtime_requires_redis():
        _LOCAL_SEMANTIC_CACHE[full_key] = (expires_at, embedding, message)
        
    redis = _require_redis() if _runtime_requires_redis() else _get_redis()
    if redis is None:
        return
        
    namespace_key = _runtime_key("semantic_cache", tenant_ns)
    payload = {
        "embedding": embedding,
        "message": _serialize_message(message),
        "expires_at": expires_at,
        "created_at_epoch": int(time.time()),
    }
    
    try:
        # Use Redis Hash to store semantic pool under the tenant namespace
        redis.hset(namespace_key, unique_key, _json_dumps(payload))
        redis.expire(namespace_key, ttl)
        logger.debug("runtime.semantic_cache.set ns=%s key=%s", tenant_ns, unique_key)
    except Exception:
        logger.warning("runtime.semantic_cache.write_failed", exc_info=True)

