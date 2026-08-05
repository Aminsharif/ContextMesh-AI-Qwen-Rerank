"""Heuristic candidate gatherer.

Pure structural signals only — NO content whitelist. The classifier in
classifier.py decides whether a candidate is actually a section heading.

Signals we consider for "could this line be a heading":
  - Markdown header (# Foo)
  - Wrapped header (=== Foo ===)
  - Numbered prefix (1.2.3 Foo)
  - All-caps short line (FOO BAR)
  - Title-case isolated short line (Foo Bar) flanked by blank lines
  - Line that does NOT end in sentence punctuation and is short

What we deliberately DO NOT do here:
  - Match any keyword (Abstract, Introduction, etc.) — that's the
    classifier's job and the whole reason this rewrite happened.
  - Prefer one candidate over another — we yield ALL plausible candidates
    and let the classifier rank them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


_MARKDOWN_HEADER_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
_WRAPPED_HEADER_RE = re.compile(r"^\s*[=\-]{2,}\s*(.+?)\s*[=\-]{2,}\s*$")
_NUMBERED_HEADER_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,3})[\)\.\-:]\s+(.+?)\s*$")
_LEADING_NUMBER_TITLE_RE = re.compile(r"^\d+(?:\.\d+)*\s+[A-Z].{0,80}$")
_ALL_CAPS_RE = re.compile(r"^[A-Z][A-Z\s\-:&,]{2,80}$")
_SENTENCE_END_RE = re.compile(r"[.!?][\"')\]]?\s*$")
# A line that LOOKS like a heading by typography only: starts with a
# capital letter, 1-6 words, mostly Title Case, no terminal punctuation.
# This catches "Abstract", "Conclusion", "Related Work", "Materials and
# Methods" — the cases that don't qualify as numbered/markdown/all-caps.
# Classifier still has the final say via cosine threshold.
_TITLE_CASE_HEADING_RE = re.compile(r"^[A-Z][A-Za-z][A-Za-z\s\-]{1,60}$")
# Reject candidates that look like emails, URLs, or filenames — these
# pollute the classifier with non-heading strings the embedding model
# can match weakly to "introduction" or "method" purely by token noise.
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+")
_URL_RE = re.compile(r"https?://|www\.|\.com\b|\.org\b|\.io\b|\.net\b")
_FILE_RE = re.compile(r"\.(pdf|docx?|txt|csv|xlsx?|html?|md|json|yaml|ya?ml)\b", re.IGNORECASE)


@dataclass
class HeadingCandidate:
    line_index: int     # 0-based index in the input lines
    raw_text: str       # the cleaned text we'd use as the section name
    surface_kind: str   # "markdown" / "wrapped" / "numbered" / "leading_number"
                        # / "all_caps" / "isolated_short"
    isolation_score: float  # 0..1, higher = more likely a heading by isolation
                            # (blank lines around, short text, no terminal punct)
    numbering_prefix: str = ""   # e.g. "1.2.3" if the heading was numbered;
                                 # used by hierarchy builder to infer depth.
                                 # Empty for unnumbered headings.


def _is_blank(line: str) -> bool:
    return not line or not line.strip()


def _isolation(lines_raw: list[str], idx: int) -> float:
    """Return 0..1 score based on whether the line stands alone."""
    n = len(lines_raw)
    score = 0.0
    if idx == 0 or _is_blank(lines_raw[idx - 1]):
        score += 0.4
    if idx == n - 1 or _is_blank(lines_raw[idx + 1]):
        score += 0.4
    line = lines_raw[idx].strip()
    if line and not _SENTENCE_END_RE.search(line):
        score += 0.2
    return min(1.0, score)


def _normalize(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip().strip(":")
    return cleaned


def _looks_like_identifier(text: str) -> bool:
    """True if the line is an email, URL, filename, or other non-prose
    identifier we don't want to classify as a heading."""
    if not text:
        return True
    if _EMAIL_RE.search(text):
        return True
    if _URL_RE.search(text):
        return True
    if _FILE_RE.search(text):
        return True
    # Mostly-digits / mostly-punct lines.
    alpha = sum(1 for ch in text if ch.isalpha())
    if alpha < max(3, len(text) // 3):
        return True
    return False


def extract_candidates(text: str) -> list[HeadingCandidate]:
    """Yield all plausible section-heading candidates from `text`.

    Returns them in line order. The classifier consumes this stream.
    """
    if not text:
        return []
    lines_raw = text.splitlines()
    lines_stripped = [ln.strip() for ln in lines_raw]
    out: list[HeadingCandidate] = []

    for idx, line in enumerate(lines_stripped):
        if not line or len(line) > 200:
            # Skip blank lines and anything paragraph-length.
            continue
        if _looks_like_identifier(line):
            # Email / URL / filename / mostly-digits — never a heading.
            continue

        if m := _MARKDOWN_HEADER_RE.match(line):
            cand = _normalize(m.group(2))
            if cand:
                out.append(HeadingCandidate(
                    line_index=idx, raw_text=cand,
                    surface_kind="markdown",
                    isolation_score=_isolation(lines_raw, idx),
                ))
            continue

        if m := _WRAPPED_HEADER_RE.match(line):
            cand = _normalize(m.group(1))
            if cand:
                out.append(HeadingCandidate(
                    line_index=idx, raw_text=cand,
                    surface_kind="wrapped",
                    isolation_score=_isolation(lines_raw, idx),
                ))
            continue

        if m := _NUMBERED_HEADER_RE.match(line):
            cand = _normalize(m.group(2))
            if cand:
                out.append(HeadingCandidate(
                    line_index=idx, raw_text=cand,
                    surface_kind="numbered",
                    isolation_score=_isolation(lines_raw, idx),
                    numbering_prefix=m.group(1) or "",
                ))
            continue

        if _LEADING_NUMBER_TITLE_RE.match(line):
            cand = _normalize(re.sub(r"^\d+(?:\.\d+)*\s+", "", line))
            num_match = re.match(r"^(\d+(?:\.\d+)*)\s+", line)
            if cand:
                out.append(HeadingCandidate(
                    line_index=idx, raw_text=cand,
                    surface_kind="leading_number",
                    isolation_score=_isolation(lines_raw, idx),
                    numbering_prefix=(num_match.group(1) if num_match else ""),
                ))
            continue

        if _ALL_CAPS_RE.match(line):
            # Title-case the all-caps text so embedding sees normal casing.
            cand = _normalize(line.title())
            if cand:
                out.append(HeadingCandidate(
                    line_index=idx, raw_text=cand,
                    surface_kind="all_caps",
                    isolation_score=_isolation(lines_raw, idx),
                ))
            continue

        # Title-case typographic heading: short, starts with capital, no
        # terminal punctuation. Catches single-word and 2-3 word headings
        # like "Abstract", "Conclusion", "Related Work", "Materials and
        # Methods" that don't qualify as numbered / markdown / all-caps.
        # We deliberately DO NOT require blank-line isolation here — PDF
        # text extraction frequently packs lines together. The classifier
        # is the actual filter; candidate extraction errs generous.
        if (
            _TITLE_CASE_HEADING_RE.match(line)
            and not _SENTENCE_END_RE.search(line)
        ):
            cand = _normalize(line)
            if cand:
                out.append(HeadingCandidate(
                    line_index=idx, raw_text=cand,
                    surface_kind="title_case",
                    isolation_score=_isolation(lines_raw, idx),
                ))
            continue

        # Final fallback for short isolated lines that don't match the
        # title-case pattern (e.g. mixed punctuation but still heading-like).
        if (
            5 <= len(line) <= 50
            and not _SENTENCE_END_RE.search(line)
            and _isolation(lines_raw, idx) >= 0.6
        ):
            cand = _normalize(line)
            if cand:
                out.append(HeadingCandidate(
                    line_index=idx, raw_text=cand,
                    surface_kind="isolated_short",
                    isolation_score=_isolation(lines_raw, idx),
                ))

    return out
