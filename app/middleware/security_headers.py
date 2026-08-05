from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings


# CSP: explicit per-directive policy. Notes on the picks:
#  - default-src 'self': everything not listed below falls back here.
#  - script-src + style-src include cdn.jsdelivr.net for FastAPI's
#    bundled Swagger UI (loaded from there by default). Without it,
#    /docs is unreachable.
#  - 'unsafe-inline' on style-src is FastAPI/Swagger requirement; the
#    XSS risk from inline styles is negligible (no script execution).
#  - script-src deliberately omits 'unsafe-inline'/'unsafe-eval'. If
#    /docs ever breaks because of this, prefer disabling docs in
#    production over weakening script-src.
#  - img-src includes data: for inline base64 images and
#    fastapi.tiangolo.com for the docs favicon.
#  - object-src 'none' kills <object>/<embed> Flash-style payloads.
#  - frame-ancestors 'none' is the modern X-Frame-Options: DENY.
#  - form-action 'self' prevents form posts that target other origins.
_DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.jsdelivr.net 'sha256-QOOQu4W1oxGqd2nbXbxiA1Di6OHQOLQD+o+G9oWL8YY='; "
    "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src 'self' https://cdn.jsdelivr.net; "
    "connect-src 'self' https://cdn.jsdelivr.net; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        settings = get_settings()
        hsts_seconds = int(getattr(settings, "ENTERPRISE_SECURITY_HSTS_SECONDS", 31536000) or 31536000)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        # Allow operators to override the policy without code changes
        # (e.g. to add a new asset CDN). When the override is set we
        # use it verbatim — no merging — so the operator stays in control.
        csp_override = str(getattr(settings, "ENTERPRISE_SECURITY_CSP_POLICY", "") or "").strip()
        response.headers.setdefault(
            "Content-Security-Policy",
            csp_override or _DEFAULT_CSP,
        )
        response.headers.setdefault("Strict-Transport-Security", f"max-age={max(0, hsts_seconds)}; includeSubDomains")
        return response


class OriginGuardMiddleware(BaseHTTPMiddleware):
    """Defense-in-depth Origin check on state-changing requests.

    The API is pure bearer-token (no cookies), so classic
    cookie-bound CSRF doesn't apply today. This middleware exists so
    that:
      1. If a future endpoint adds cookie or session auth, the guard
         is already in place — no retrofit needed.
      2. Misconfigured edge proxies that bypass CORS preflight still
         get caught by an explicit Origin check at the app layer.

    Strategy: for unsafe methods (POST/PUT/PATCH/DELETE), if the
    request carries an Origin header AND that Origin is not in the
    CORS allowlist, refuse with 403. Requests with no Origin header
    pass through (server-to-server callers, curl). The plan exempts
    bearer-token API routes by design — bearer headers don't ride
    along on cross-origin form posts, so no separate exemption list
    is needed.
    """

    _UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    async def dispatch(self, request, call_next):
        if request.method not in self._UNSAFE_METHODS:
            return await call_next(request)
        origin = (request.headers.get("origin") or "").strip()
        if not origin:
            return await call_next(request)
        allowed = set(get_settings().cors_allowed_origins())
        if origin in allowed:
            return await call_next(request)
        return JSONResponse(
            status_code=403,
            content={
                "message": "Origin not permitted for state-changing requests",
                "code": "origin_forbidden",
            },
        )
