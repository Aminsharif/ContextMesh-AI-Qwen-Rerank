"""Per-request logging middleware.

Wires a unique `request_id` into the contextvars store so every log line
emitted during the request includes it. The id also flows back to the
client via the `X-Request-ID` response header — clients can pass this
back to support so an incident can be traced end-to-end.

Honors a client-supplied `X-Request-ID` (capped at 128 chars and trimmed
of whitespace) so an upstream load balancer / API gateway can stamp the
trace id and we'll thread it through. If the header is missing or unusable,
we generate a fresh uuid4 hex string.
"""

from __future__ import annotations

import logging
import re
import time
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import (
    reset_request_id,
    set_request_id,
)


_REQUEST_ID_HEADER = "X-Request-ID"
# Conservative pattern: alnum + a few separators, capped at 128 chars.
# Anything weird → regenerate. Stops a malicious client from injecting
# log-line forging characters via this header.
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9_\-:.]{1,128}$")


def _resolve_incoming_request_id(request: Request) -> str:
    incoming = request.headers.get(_REQUEST_ID_HEADER, "").strip()
    if incoming and _VALID_REQUEST_ID.match(incoming):
        return incoming
    return uuid4().hex


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = _resolve_incoming_request_id(request)
        token = set_request_id(request_id)
        start = time.perf_counter()
        response: Response | None = None
        logger = logging.getLogger("request")
        try:
            response = await call_next(request)
            return response
        except Exception:
            logger.exception(
                "request.unhandled_error",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                },
            )
            raise
        finally:
            duration_ms = (time.perf_counter() - start) * 1000
            status_code = getattr(response, "status_code", 500)
            logger.info(
                "request.completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": round(duration_ms, 2),
                    "status_code": status_code,
                },
            )
            if response is not None:
                response.headers[_REQUEST_ID_HEADER] = request_id
            reset_request_id(token)
