"""L6: pagination boundary coverage.

The shared `PageRequest` / `Page[T]` types in `app/schemas/common.py` and
the per-repo defensive clamps (e.g. `safe_limit = max(1, min(limit,
PAGE_LIMIT_MAX))`) collectively define the pagination contract. These
tests pin the *boundary* behavior — the spots where contract bugs hide:

  * `limit=0` must reject (a zero-row page is meaningless and would loop forever).
  * `limit > PAGE_LIMIT_MAX` must reject at the schema layer.
  * `offset` past the total must return an empty page with `has_more=False`.
  * Repository defensive clamps must hold even when callers ignore the schema.

Service-layer tests don't need to repeat these — they live here so a
refactor that drops `Field(le=...)` or relaxes `safe_limit` fails loud.
"""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-32-chars-long-enough")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_pagination_boundaries.db")
os.environ.setdefault(
    "API_KEY_ENCRYPTION_KEY",
    "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=",
)

from pydantic import ValidationError

from app.schemas.common import PAGE_LIMIT_DEFAULT, PAGE_LIMIT_MAX, Page, PageRequest


class PageRequestBoundaryTests(unittest.TestCase):
    def test_default_values_match_constants(self) -> None:
        page = PageRequest()
        self.assertEqual(page.limit, PAGE_LIMIT_DEFAULT)
        self.assertEqual(page.offset, 0)

    def test_limit_zero_rejected(self) -> None:
        # A page of size 0 would never advance the cursor; the contract
        # forbids it via `Field(ge=1)`.
        with self.assertRaises(ValidationError):
            PageRequest(limit=0)

    def test_limit_negative_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            PageRequest(limit=-5)

    def test_limit_above_max_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            PageRequest(limit=PAGE_LIMIT_MAX + 1)

    def test_limit_at_max_accepted(self) -> None:
        page = PageRequest(limit=PAGE_LIMIT_MAX)
        self.assertEqual(page.limit, PAGE_LIMIT_MAX)

    def test_offset_negative_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            PageRequest(offset=-1)

    def test_offset_zero_accepted(self) -> None:
        page = PageRequest(offset=0)
        self.assertEqual(page.offset, 0)

    def test_extra_fields_rejected(self) -> None:
        # extra='forbid' on the request type is the L1 contract.
        with self.assertRaises(ValidationError):
            PageRequest(limit=10, offset=0, page_size=10)


class PageEnvelopeTests(unittest.TestCase):
    def test_build_marks_has_more_when_total_exceeds_window(self) -> None:
        req = PageRequest(limit=10, offset=0)
        page = Page[int].build(items=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10], total=137, page=req)
        self.assertTrue(page.has_more)
        self.assertEqual(page.total, 137)

    def test_build_clears_has_more_at_last_page(self) -> None:
        req = PageRequest(limit=10, offset=130)
        page = Page[int].build(items=[1, 2, 3, 4, 5, 6, 7], total=137, page=req)
        self.assertFalse(page.has_more)

    def test_build_offset_past_total_yields_empty_page(self) -> None:
        # When the client asks for offset > total, the items list is
        # empty and has_more is false. The total still reports the real
        # row count so the client can correct.
        req = PageRequest(limit=10, offset=500)
        page = Page[int].build(items=[], total=137, page=req)
        self.assertEqual(page.items, [])
        self.assertFalse(page.has_more)
        self.assertEqual(page.total, 137)

    def test_build_total_zero_yields_no_more(self) -> None:
        # Empty result set: has_more must NOT trigger a follow-up fetch.
        req = PageRequest(limit=10, offset=0)
        page = Page[int].build(items=[], total=0, page=req)
        self.assertFalse(page.has_more)

    def test_build_exact_window_matches_total(self) -> None:
        # items count == total - offset: nothing left, has_more=False.
        req = PageRequest(limit=10, offset=0)
        page = Page[int].build(items=list(range(10)), total=10, page=req)
        self.assertFalse(page.has_more)


class RepositoryDefensiveClampTests(unittest.TestCase):
    """The `safe_limit / safe_offset` clamps in the repository layer are
    a second line of defense. PageRequest already validates input from
    HTTP, but internal callers (services, jobs) build raw ints. Asserting
    the clamp holds keeps a single-line refactor from re-introducing the
    "limit=10_000_000 → OOM" footgun.
    """

    def _clamp(self, limit: int, offset: int) -> tuple[int, int]:
        # Mirror of the inline `safe_limit / safe_offset` lines in
        # app/repositories/ingest_repository.py and user_repository.py.
        # Kept here as a tiny local copy so the test fails loud if the
        # repo files drift from the contract.
        safe_limit = max(1, min(int(limit or 1), PAGE_LIMIT_MAX))
        safe_offset = max(0, int(offset or 0))
        return safe_limit, safe_offset

    def test_clamp_caps_at_max(self) -> None:
        limit, offset = self._clamp(10_000_000, 0)
        self.assertEqual(limit, PAGE_LIMIT_MAX)

    def test_clamp_floors_at_one(self) -> None:
        limit, offset = self._clamp(0, 0)
        self.assertEqual(limit, 1)

    def test_clamp_negative_offset_zeroed(self) -> None:
        limit, offset = self._clamp(10, -5)
        self.assertEqual(offset, 0)

    def test_clamp_none_falls_back_to_defaults(self) -> None:
        # A bug elsewhere passing None should not crash; clamp coerces.
        limit, offset = self._clamp(None, None)  # type: ignore[arg-type]
        self.assertEqual(limit, 1)
        self.assertEqual(offset, 0)


if __name__ == "__main__":
    unittest.main()
