import re


def validate_password_strength(password: str) -> bool:
    if len(password) < 8:
        return False
    if not re.search(r"[A-Z]", password):
        return False
    if not re.search(r"[a-z]", password):
        return False
    if not re.search(r"\d", password):
        return False
    return True


# R11: search-input hardening for ILIKE filters.
#
# SQLAlchemy's `.ilike(value)` parameter-binds `value`, so the f-string
# patterns we audited (`User.email.ilike(f"%{search}%")`) are safe from
# classical SQL injection. The residual risk is *LIKE-wildcard injection*:
# a user passing "%" or "%%%%%" turns the bounded prefix/suffix search
# into a full-table scan, and unbounded `search` length lets a single
# request DoS the table. Both are cheap to fix at the edge.
#
# This helper does two things:
#   1. Escapes the LIKE meta-characters (% _ \) so user `%` is matched
#      literally, preserving the operator's intent ("contains substring").
#   2. Truncates to MAX_SEARCH_LENGTH so a 10MB query string can't reach
#      the planner.
#
# Repositories pass the result back into `.ilike(f"%{x}%")`; SQLAlchemy
# binds the whole pattern as one parameter and Postgres treats the
# escaped meta-chars literally because we set `escape="\\"` at the call
# site (LIKE/ILIKE default escape is empty in Postgres).

MAX_SEARCH_LENGTH = 200
_LIKE_META = re.compile(r"([\\%_])")


def safe_search_pattern(value: str | None, max_length: int = MAX_SEARCH_LENGTH) -> str | None:
    """Escape LIKE metacharacters and cap length for ILIKE filters.

    Returns None when the input is empty/None so callers can treat
    "no search term" the same as before. Pair the result with
    `.ilike(pattern, escape="\\\\")`.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > max_length:
        text = text[:max_length]
    return _LIKE_META.sub(r"\\\1", text)
