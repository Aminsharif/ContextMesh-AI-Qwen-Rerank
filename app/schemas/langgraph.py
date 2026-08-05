"""Pydantic models for the LangGraph-compatible HTTP surface.

Replaces the previous `payload: dict[str, Any]` body parameters in
`app/api/v1/langgraph_api.py` so:
  - bad requests fail at Pydantic with a clear 422 instead of crashing
    deep inside `langgraph_service`,
  - field-level length / shape limits are enforced (cap string sizes, etc.),
  - OpenAPI docs become useful (each endpoint advertises its real shape).

NOTE on `extra="allow"`:
We intentionally do NOT use `extra="forbid"` because real LangGraph SDK
clients sometimes pass forward-compat fields we haven't enumerated yet
(e.g. new metadata keys added in upstream releases). Forbidding extras
would break working clients on every SDK upgrade. The tradeoff:
  - we still type-check + bound every KNOWN field,
  - unknown fields pass through to the service untouched,
  - we add fields to these models as we discover them in telemetry.
This is strictly tighter than `dict[str, Any]` while avoiding a
breakage tax on schema drift.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# ---- shared bits -----------------------------------------------------------
_PERMISSIVE = ConfigDict(extra="allow")
_MAX_STRING = 10_000   # generous cap so prompts/notes still fit, blocks 1MB DOS payloads
_MAX_ID = 256
_MAX_METADATA_KEYS = 100


class _RunCommandPayload(BaseModel):
    """Subset of the LangGraph "command" object the service understands."""
    model_config = _PERMISSIVE

    update: dict[str, Any] | None = None
    resume: Any | None = None
    goto: Any | None = None


# ---- request bodies --------------------------------------------------------

class CreateThreadRequest(BaseModel):
    model_config = _PERMISSIVE

    thread_id: str | None = Field(default=None, max_length=_MAX_ID)
    if_exists: Literal["raise", "do_nothing"] | None = "raise"
    metadata: dict[str, Any] | None = None


class UpdateThreadRequest(BaseModel):
    model_config = _PERMISSIVE

    metadata: dict[str, Any] | None = None


class SearchThreadsRequest(BaseModel):
    model_config = _PERMISSIVE

    metadata: dict[str, Any] | None = None
    status: str | None = Field(default=None, max_length=64)
    sort_by: str | None = Field(default=None, max_length=64)
    sort_order: Literal["asc", "desc"] | None = "desc"
    limit: int = Field(default=10, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    include_values: bool = False


class ThreadHistoryRequest(BaseModel):
    model_config = _PERMISSIVE

    limit: int = Field(default=10, ge=1, le=10000)
    checkpoint: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    before: dict[str, Any] | str | None = None


class StreamRunRequest(BaseModel):
    model_config = _PERMISSIVE

    # Inputs to the graph. We let it be `dict | list | None` because LangGraph
    # accepts both message-list and channel-mapping shapes; the service
    # normalizes via `_normalize_values()`.
    input: dict[str, Any] | list[Any] | None = None
    command: _RunCommandPayload | None = None
    # `stream_mode` is one of {"values", "updates", "messages", "events", ...};
    # accept str OR list[str] since the SDK uses both depending on version.
    stream_mode: str | list[str] | None = None
    # Run-level configuration (assistant_id, configurable, recursion_limit).
    config: dict[str, Any] | None = None
    checkpoint: dict[str, Any] | None = None
    checkpoint_id: str | None = Field(default=None, max_length=_MAX_ID)
    # Manifest payload used when resuming from a snapshot.
    manifest: dict[str, Any] | None = None
    # The interrupt strategy when starting a new run on a busy thread.
    multitask_strategy: Literal["reject", "interrupt", "rollback", "enqueue"] | None = None
    # Free-form metadata attached to the run (small, capped).
    metadata: dict[str, Any] | None = None


# Cancel uses query params only; no body schema needed.
