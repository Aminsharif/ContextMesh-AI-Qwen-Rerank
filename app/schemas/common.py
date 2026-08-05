from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field


class ResponseModel(BaseModel):
    success: bool
    message: str
    data: Optional[Any] = None
    meta: Optional[Any] = None
    errors: Optional[Any] = None


# R12: shared pagination contract.
#
# Before this, every router declared its own `limit/offset = Query(...)`
# with ad-hoc caps (some 100, some 200, some 5000), and repositories
# accepted raw `int` arguments with no upper bound — a process-internal
# caller could pass `limit=10_000_000` and OOM the worker. Centralizing
# here means:
#   * Routers build a `PageRequest` from the Query params; the cap lives
#     in one place and ratchets uniformly when we change it.
#   * Repositories accept `PageRequest`-derived ints they can trust.
#   * Responses can wrap their result in `Page[T]` so the client always
#     sees the same shape (`items`, `total`, `limit`, `offset`,
#     `has_more`) — no more guessing whether a given endpoint returns
#     `{users, total}` vs `{data, meta}`.
#
# The hard cap (PAGE_LIMIT_MAX = 200) matches the audit recommendation.
# Endpoints that genuinely need more (e.g., admin export) should opt out
# via their own validators, not by silently accepting unbounded `limit`.

PAGE_LIMIT_DEFAULT = 20
PAGE_LIMIT_MAX = 200

T = TypeVar("T")


class PageRequest(BaseModel):
    """Validated pagination input used by API and repository layers.

    Build via `PageRequest(limit=..., offset=...)` — Pydantic enforces
    the bounds on construction, so by the time the repository sees it,
    the values are already safe to pass to `LIMIT`/`OFFSET`.
    """

    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=PAGE_LIMIT_DEFAULT, ge=1, le=PAGE_LIMIT_MAX)
    offset: int = Field(default=0, ge=0)


class Page(BaseModel, Generic[T]):
    """Stable response envelope for paginated lists.

    `has_more` is computed from `total > offset + len(items)` so the
    client doesn't have to redo the arithmetic; callers should treat
    it as the canonical "should I fetch the next page?" signal.
    """

    model_config = ConfigDict(extra="forbid")

    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=PAGE_LIMIT_MAX)
    offset: int = Field(ge=0)
    has_more: bool

    @classmethod
    def build(cls, items: list[T], total: int, page: PageRequest) -> "Page[T]":
        return cls(
            items=items,
            total=total,
            limit=page.limit,
            offset=page.offset,
            has_more=(page.offset + len(items)) < total,
        )
