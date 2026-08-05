"""Structured JSON logging with contextvar-based correlation IDs.

Every log line emits as a single JSON object so log aggregators (ELK,
Datadog, Loki, GCP Logging) can parse fields without regex hacks. A
`request_id` propagates from the FastAPI middleware through every log
call in the same task — services don't need to thread it through args.

Used in:
  - `app/middleware/request_logging.py`     sets request_id per HTTP request
  - `app/worker/indexing.py`                sets request_id per RQ job (job_id)
  - any service can call `set_correlation_id(...)` for a custom scope
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.core.config import get_settings


# --- correlation-id store ---------------------------------------------------
# `contextvars` is the only safe primitive across asyncio tasks AND threads:
# each Task / thread sees its own copy without leaking across siblings.
_REQUEST_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
_JOB_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("job_id", default=None)
_TENANT_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("tenant_id", default=None)


def set_request_id(value: str | None) -> contextvars.Token[str | None]:
    """Set the current request_id. Returns a token to reset it later."""
    return _REQUEST_ID.set(value)


def get_request_id() -> str | None:
    return _REQUEST_ID.get()


def reset_request_id(token: contextvars.Token[str | None]) -> None:
    _REQUEST_ID.reset(token)


def set_job_id(value: str | None) -> contextvars.Token[str | None]:
    return _JOB_ID.set(value)


def get_job_id() -> str | None:
    return _JOB_ID.get()


def reset_job_id(token: contextvars.Token[str | None]) -> None:
    _JOB_ID.reset(token)


def set_tenant_id(value: str | None) -> contextvars.Token[str | None]:
    return _TENANT_ID.set(value)


def get_tenant_id() -> str | None:
    return _TENANT_ID.get()


def reset_tenant_id(token: contextvars.Token[str | None]) -> None:
    _TENANT_ID.reset(token)


# --- JSON formatter ---------------------------------------------------------
# Reserved attributes added by `logging.LogRecord` itself; callers can't
# pass these through `extra=`. We use this set to filter out duplicates
# when extracting custom fields.
_RESERVED_ATTRS = {
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "message", "asctime",
}


class JsonFormatter(logging.Formatter):
    """Render every record as a single-line JSON object.

    Keeps logs greppable AND parseable. Fields:
      * timestamp        ISO 8601 UTC
      * level            DEBUG/INFO/...
      * logger           record.name
      * message          rendered (% formatted) message
      * request_id       from contextvars, if set
      * job_id           from contextvars, if set
      * tenant_id        from contextvars, if set
      * exc_type         class name only (no traceback) on errors
      * exc_traceback    multi-line traceback as a string
      * any custom field passed via `extra={...}`

    We DO NOT include source file/line by default — too noisy. Operators
    who want them should grep the raw formatter output (still includes
    `pathname:lineno` in `record` for filters).
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = _REQUEST_ID.get()
        if request_id:
            payload["request_id"] = request_id
        job_id = _JOB_ID.get()
        if job_id:
            payload["job_id"] = job_id
        tenant_id = _TENANT_ID.get()
        if tenant_id:
            payload["tenant_id"] = tenant_id
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            payload["exc_traceback"] = "".join(traceback.format_exception(*record.exc_info))
        # Include any explicit `extra=` fields (e.g. logger.info(..., extra={"foo": 1})).
        for k, v in record.__dict__.items():
            if k in _RESERVED_ATTRS or k.startswith("_"):
                continue
            if k in payload:
                continue
            payload[k] = _safe_jsonable(v)
        try:
            return json.dumps(payload, ensure_ascii=False, default=str)
        except Exception:
            # Last-resort: drop weird values rather than swallow the log.
            safe = {k: str(v) for k, v in payload.items()}
            return json.dumps(safe, ensure_ascii=False)


def _safe_jsonable(value: Any) -> Any:
    """Best-effort coerce a value to something json.dumps can handle.
    Keeps simple types; falls back to repr() for anything weird."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_safe_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _safe_jsonable(v) for k, v in value.items()}
    return repr(value)


# --- PII redaction filter ---------------------------------------------------
# Worker logs include user emails, document content fragments, and prompt
# bodies. GDPR/SOC2 want them gone. We run on the formatter-bound message
# so both `logger.info("user=%s", email)` (post-format) and structured
# extras get scrubbed. Patterns target high-confidence shapes — emails,
# obvious bearer tokens, long alphanumeric secrets, IPv4 — and leave
# free-form English alone (truncating user text would make the logs
# useless for debugging).
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_BEARER_RE = re.compile(r"(?i)(bearer\s+|authorization:\s*bearer\s+)[A-Za-z0-9._\-]{12,}")
_API_KEY_RE = re.compile(
    r"(?i)\b(api[_\-]?key|secret|token|password|passwd|access[_\-]?key)\b\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{8,})['\"]?"
)
_LONG_HEX_RE = re.compile(r"\b[a-fA-F0-9]{32,}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# Sensitive structured-extra keys we always nuke regardless of value shape.
_PII_KEYS = {
    "email", "user_email", "password", "passwd", "secret", "api_key",
    "apikey", "access_token", "refresh_token", "authorization", "auth",
    "token", "cookie", "session_id", "ssn",
    # Free-text fields known to carry document content / user prompts.
    "document_text", "document_body", "page_content", "prompt", "completion",
    "message_content", "chunk_text", "raw_text",
}


def _redact_text(value: str) -> str:
    if not isinstance(value, str) or not value:
        return value
    redacted = _EMAIL_RE.sub("<email>", value)
    redacted = _BEARER_RE.sub(lambda m: f"{m.group(1)}<redacted>", redacted)
    redacted = _API_KEY_RE.sub(lambda m: f"{m.group(1)}=<redacted>", redacted)
    redacted = _LONG_HEX_RE.sub("<hex>", redacted)
    redacted = _IPV4_RE.sub("<ip>", redacted)
    return redacted


def _redact_value(key: str, value: Any) -> Any:
    if key.lower() in _PII_KEYS:
        return "<redacted>"
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {k: _redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_redact_value(key, v) for v in value)
    return value


class PiiRedactionFilter(logging.Filter):
    """Strip emails, tokens, and obvious secrets from log records.

    Runs as a `logging.Filter` so both formatters (JSON + plain text) inherit
    the redaction. Mutates `record.msg` AND any `extra=` payload — JSON
    formatter reads `record.__dict__` for extras, so scrubbing both is
    necessary. Disable with `LOG_REDACT_PII=false` for local debugging
    when you genuinely need to see raw values.
    """

    def __init__(self, enabled: bool = True) -> None:
        super().__init__()
        self.enabled = enabled

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.enabled:
            return True
        # `record.msg` may be a non-string (rare but legal). Only redact strs.
        if isinstance(record.msg, str):
            record.msg = _redact_text(record.msg)
        if record.args:
            try:
                if isinstance(record.args, dict):
                    record.args = {k: _redact_value(str(k), v) for k, v in record.args.items()}
                elif isinstance(record.args, tuple):
                    record.args = tuple(_redact_value("", v) for v in record.args)
            except Exception:
                # Don't drop a log line because redaction tripped on weird args.
                pass
        # Walk `extra=` fields injected onto the record.
        for k in list(record.__dict__.keys()):
            if k in _RESERVED_ATTRS or k.startswith("_"):
                continue
            try:
                record.__dict__[k] = _redact_value(k, record.__dict__[k])
            except Exception:
                continue
        return True


# --- plain-text formatter (kept for dev convenience) ------------------------
class _PlainTextFormatter(logging.Formatter):
    """Fallback formatter that mirrors the historical layout. Used only
    when LOG_JSON=false — useful for human-readable local development."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        bits: list[str] = []
        for key, var in (("rid", _REQUEST_ID), ("job", _JOB_ID), ("tenant", _TENANT_ID)):
            v = var.get()
            if v:
                bits.append(f"{key}={v}")
        if bits:
            base = f"{base} [{' '.join(bits)}]"
        return base


def configure_logging() -> None:
    """Configure root logger for the running process.

    Default: JSON formatter to stdout + rotating file. To get the legacy
    plain-text format (useful for `tail -f` during local dev), export
    `LOG_JSON=false`.
    """
    settings = get_settings()
    log_dir = Path(settings.LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "app.log"

    use_json = (os.getenv("LOG_JSON", "true").strip().lower() not in {"0", "false", "no", "off"})
    formatter: logging.Formatter = JsonFormatter() if use_json else _PlainTextFormatter()

    file_handler = RotatingFileHandler(
        log_file, maxBytes=10 * 1024 * 1024, backupCount=5
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler(stream=sys.stdout)
    console_handler.setFormatter(formatter)

    # M4: PII redaction. Filters run before formatters; attaching to each
    # handler ensures every sink (file + stdout) sees the scrubbed record.
    redact_pii = (os.getenv("LOG_REDACT_PII", "true").strip().lower() not in {"0", "false", "no", "off"})
    pii_filter = PiiRedactionFilter(enabled=redact_pii)
    file_handler.addFilter(pii_filter)
    console_handler.addFilter(pii_filter)

    root_logger = logging.getLogger()
    root_logger.setLevel(settings.LOG_LEVEL)
    root_logger.handlers = [file_handler, console_handler]
