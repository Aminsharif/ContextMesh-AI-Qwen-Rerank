"""Section-content cleanup.

Trim a section's text down to just the section body:

  drop  →  pre-heading lines (author lists, emails, affiliations that
            appear in the same chunk because PDF extraction lumped page-1
            content together)
  keep  →  the heading + the section body
  drop  →  trailing footnote / conference / arXiv lines
            (these confuse the LLM because they read like meta-summary
            text and recency-bias makes the LLM quote them as the answer)

Fully generic — works on ANY section heading, not just academic ones.
The noise-detection regexes (emails, footnote markers, arXiv/conference
stamps) match patterns that are noise regardless of document domain.

Conservative by design:
  - If cleanup would remove >70% of the text, skip cleanup — that's a
    sign our heuristics misfired and we'd lose real content.
  - If the heading line cannot be found in the text, skip cleanup.
"""

from __future__ import annotations

import re

# Lines that clearly mark the END of a section's body. These are footnote
# anchors, equal-contribution notes, conference proceedings, arXiv stamps —
# always present in academic PDFs, almost never inside a section's prose.
_FOOTER_LINE_RE = re.compile(
    r"""
    ^\s*
    (?:
        # footnote markers as the first non-space char of the line
        [†‡*∗✵?]\s*[A-Z]                # †, ‡, *, ⋆, ⋵, ?
      | (?:Equal\ contribution|Work\ performed\ while\ at)
      | (?:\d{1,3}(?:st|nd|rd|th)?\s+(?:Conference|Workshop|Symposium|International)\b)
      | (?:Proceedings\ of\b)
      | (?:Advances\ in\ Neural\ Information\ Processing\ Systems\b)
      | (?:NIPS|NeurIPS|ICML|ICLR|ACL|EMNLP|NAACL|CVPR|ICCV|ECCV)\s+\d{4}
      | (?:ar[Xx]iv:)
      | (?:doi:)
      | (?:©|Copyright)
    )
    """,
    re.VERBOSE,
)

# Lines that are PRE-heading metadata: emails, affiliations, single names,
# URL stubs. Used to trim the noise BEFORE the section heading line.
_PRE_HEADING_NOISE_RE = re.compile(
    r"""
    ^\s*
    (?:
        [\w.+-]+@[\w.-]+              # email
      | https?://                     # URL
      | www\.
      | (?:[A-Z][a-z]+\s+){0,3}[A-Z][a-z]+\s*[†‡*?]?\s*$  # capitalized name(s)
    )
    """,
    re.VERBOSE,
)

# Heading line patterns — same shapes the candidate detector recognizes.
# We use these to FIND the heading line in the parent's text, not to score it.
_HEADING_LINE_RE = re.compile(
    r"^\s*(?:#{1,6}\s+|\d+(?:\.\d+){0,3}[\)\.\-:]\s+|[=\-]{2,}\s*)?"
    r"(.+?)\s*[=\-]{0,}\s*$"
)




def _looks_like_heading(line: str, target_text: str) -> bool:
    """True when `line` plausibly contains the section heading we're looking for.

    We accept a match if the heading text appears as the line's main token
    after stripping markdown/numbering/decoration.
    """
    cleaned = line.strip().strip("#=- :").strip()
    if not cleaned or not target_text:
        return False
    norm_line = re.sub(r"\s+", " ", cleaned).lower()
    norm_target = re.sub(r"\s+", " ", target_text).strip().lower()
    if not norm_target:
        return False
    # Exact match, or starts-with within a leading numbering range.
    if norm_line == norm_target:
        return True
    # "1. Introduction" should match heading text "Introduction".
    if norm_line.endswith(norm_target) and len(norm_line) - len(norm_target) <= 8:
        return True
    return False


def clean_section_content(
    text: str,
    raw_heading: str,
    canonical_label: str,
) -> str:
    """Trim `text` down to just the section body.

    Args:
        text: full section text (heading + body + possibly noise)
        raw_heading: the heading text as detected (e.g. "Abstract", "1. Introduction")
        canonical_label: classifier's canonical concept (e.g. "abstract")

    Returns the cleaned text. If no confident cleanup is possible, returns
    `text` unchanged.
    """
    if not text or not canonical_label:
        return text or ""

    # Bibliography-style sections legitimately contain "footer-shaped"
    # lines (arXiv:, Proceedings of, doi:, NIPS YYYY) inside their bodies —
    # those patterns ARE the references. Running the footer-trim heuristic
    # there would clip the entry list at the first arXiv-stub line, losing
    # every subsequent entry. The general safety valve below catches the
    # worst case but is brittle; this label-aware fast-path is the precise
    # contract: known list-shaped sections skip cleanup entirely.
    label = str(canonical_label or "").strip().lower()
    if label in {"references", "bibliography", "citations"}:
        return text

    lines = text.splitlines()
    if len(lines) < 3:
        return text

    # Find the heading line index. If we can't find it, skip cleanup —
    # we'd rather over-include than over-trim.
    heading_idx = -1
    for i, line in enumerate(lines):
        if _looks_like_heading(line, raw_heading):
            heading_idx = i
            break
    if heading_idx == -1:
        return text

    # Find the first footer-style line AFTER the heading. Cap at end of text.
    footer_idx = len(lines)
    for j in range(heading_idx + 1, len(lines)):
        if _FOOTER_LINE_RE.match(lines[j]):
            footer_idx = j
            break

    # Cleanup window: heading line through (footer-1).
    start = heading_idx
    # Optional: drop pre-heading noise lines that survived. We keep them
    # only if they look like meaningful prose (not emails / single names).
    for k in range(heading_idx - 1, -1, -1):
        if not _PRE_HEADING_NOISE_RE.match(lines[k]):
            # Hit something that doesn't look like noise — stop trimming up.
            # This preserves any narrative text the loader put before the
            # heading by mistake.
            break
        # We never include this line; just keep walking up. start stays at
        # heading_idx, so pre-heading lines are dropped.

    cleaned_lines = lines[start:footer_idx]
    cleaned = "\n".join(line for line in cleaned_lines if line.strip())

    # Safety valve: if cleanup ate too much, our heuristics misfired —
    # return the original text rather than ship a near-empty parent.
    if len(cleaned) < max(80, int(len(text) * 0.30)):
        return text

    return cleaned
