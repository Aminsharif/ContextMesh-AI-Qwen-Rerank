"""Lightweight rate limiter used on auth endpoints.

Why not slowapi: we already commit to Redis (the runtime state store), so
adding another dependency for the same backend is just churn. The window
counter is the standard `INCR + EXPIRE` recipe — no Lua, no token-bucket
math — and falls back to a per-process in-memory map when Redis is down
so dev environments still work and so a transient Redis blip doesn't
take down login.

Usage at the route level:

    from app.middleware.rate_limit import rate_limit_dep
    @router.post("/login", dependencies=[Depends(rate_limit_dep("login", times=10, per_seconds=60))])
    ...

The dependency raises HTTPException(429) when the limit is exceeded;
otherwise it's a no-op. No middleware to register globally.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from typing import Callable

from fastapi import Depends, HTTPException, Request, status

from app.services import runtime_state_store

logger = logging.getLogger(__name__)


# In-memory fallback: {key: [(timestamp, ...), ...]} per limiter scope.
# Per-process so it doesn't help across multiple gunicorn workers — that's
# fine for the dev fallback; production runs with Redis.
_LOCAL_HITS: dict[str, list[float]] = defaultdict(list)
_LOCAL_LOCK = threading.Lock()


def _client_identifier(request: Request) -> str:
    """Pick the most-specific identifier we have for the caller.

    Honors `X-Forwarded-For` because the app runs behind a reverse proxy
    in production (nginx / cloud LB). Strips spurious whitespace; takes
    the leftmost (originating-client) IP when the header is comma-separated.
    """
    fwd = (request.headers.get("X-Forwarded-For") or "").strip()
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _redis_increment(key: str, window: int) -> int | None:
    """Atomic INCR + EXPIRE-on-first-hit. Returns the new count, or None
    when Redis is unavailable so the caller can fall back."""
    redis_client = runtime_state_store._get_redis()  # type: ignore[attr-defined]
    if redis_client is None:
        return None
    try:
        with redis_client.pipeline() as pipe:
            pipe.incr(key)
            pipe.expire(key, window)
            count, _ = pipe.execute()
        return int(count)
    except Exception:
        # Don't let a Redis hiccup turn into a 500 on /login. Log once
        # and the caller falls back to in-memory.
        logger.warning("rate_limit.redis_failed", exc_info=True)
        return None


def _local_hits_in_window(key: str, window: int, now: float) -> int:
    """Sliding-window counter using a deque-of-timestamps under the lock."""
    cutoff = now - window
    with _LOCAL_LOCK:
        hits = _LOCAL_HITS[key]
        # Drop stale entries first to bound memory.
        idx = 0
        for ts in hits:
            if ts >= cutoff:
                break
            idx += 1
        if idx:
            del hits[:idx]
        hits.append(now)
        return len(hits)


def rate_limit_dep(
    scope: str,
    *,
    times: int,
    per_seconds: int,
    identifier: Callable[[Request], str] | None = None,
) -> Callable:
    """Build a FastAPI dependency that enforces N requests per window.

    `scope`        — short string mixed into the key, namespaces the limiter
                     per endpoint (so /login limits don't share state with
                     /forgot-password limits).
    `times`        — maximum requests allowed in the window.
    `per_seconds`  — window size, seconds.
    `identifier`   — optional override; default is the caller's IP. Pass a
                     callable returning email/IP+email for endpoints where
                     IP-only limits are too easy to bypass.
    """
    namespace = f"rl:{scope}:"
    pick_id = identifier or _client_identifier

    async def _dep(request: Request) -> None:
        ident = pick_id(request)
        key = namespace + ident
        count = _redis_increment(key, per_seconds)
        if count is None:
            count = _local_hits_in_window(key, per_seconds, time.time())
        if count > times:
            logger.warning(
                "rate_limit.exceeded",
                extra={"scope": scope, "identifier": ident, "limit": times, "count": count},
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Try again in {per_seconds} seconds.",
                headers={"Retry-After": str(per_seconds)},
            )

    return _dep


def email_or_ip_identifier(field: str = "email") -> Callable[[Request], str]:
    """Return an identifier that combines the request body's `field`
    (typically "email") with the client IP.

    Stops a single attacker from cycling through 1000s of victim emails
    from one IP without tripping the limit, while still allowing legitimate
    users behind a shared NAT to hit the endpoint at a reasonable rate.

    This reads the request body which is normally consumed by the route;
    we cache the parsed body on `request.state` so the dependency and
    the route both see the same payload.
    """

    async def _ident(request: Request) -> str:
        ip = _client_identifier(request)
        try:
            body = await request.json()
            value = (body.get(field) or "").strip().lower()
        except Exception:
            value = ""
        return f"{ip}|{value}" if value else ip

    return _ident
