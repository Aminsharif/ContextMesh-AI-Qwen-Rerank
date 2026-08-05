"""Shared helpers for LLM provider modules.

Every provider's `create()` should call `default_llm_kwargs()` to inherit
the timeout / retry policy from `app.core.config.Settings`. Each provider
applies the values via whichever kwargs the underlying LangChain class
accepts (`timeout`, `request_timeout`, `default_request_timeout`, etc.) —
they're stubbornly inconsistent across packages.
"""

from __future__ import annotations

from typing import Any


def default_llm_kwargs() -> dict[str, Any]:
    """Return ``{'timeout': float, 'max_retries': int}`` from settings.

    Late-imports `get_settings()` so test code can monkey-patch without
    forcing a config load at module import time.
    """
    from app.core.config import get_settings

    s = get_settings()
    return {
        "timeout": float(getattr(s, "LLM_REQUEST_TIMEOUT_SECONDS", 30.0) or 30.0),
        "max_retries": int(getattr(s, "LLM_MAX_RETRIES", 2) or 2),
    }
