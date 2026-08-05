"""Section detection entry points.

Two public functions:

  - detect_sections(text)         -> list[SectionDetection]
        Full structured output. ALL detected headings, in line order.

  - detect_primary_section(text)  -> str
        Backwards-compatible drop-in for the old _extract_section_from_text:
        returns the raw heading text of the SINGLE most relevant section,
        or "" if none. Used by worker/indexing.py via the seam in
        _extract_section_from_text.

A side-channel exposed for the indexing.py call site: after
detect_primary_section() returns, the caller can ask
was_last_classification_confident() to know whether the returned heading
is a strong semantic match (and should override stale upstream metadata).
This keeps the function signature backwards-compatible while still
letting the caller make good decisions.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from app.ingest.section_detection.candidates import HeadingCandidate, extract_candidates
from app.ingest.section_detection.classifier import (
    ACCEPT_CONFIDENCE,
    REJECT_CONFIDENCE,
    ClassifiedCandidate,
    classify,
    is_uncertain,
)
from app.ingest.section_detection import llm_validator


@dataclass
class SectionDetection:
    line_index: int          # where in the input text this heading was found
    raw_text: str            # the heading text as the doc had it (e.g. "1. Introduction")
    canonical_label: str     # canonical concept the classifier matched (e.g. "introduction")
    confidence: float        # cosine similarity (0..1) to the matching centroid
    surface_kind: str        # which heuristic emitted this candidate
    numbering_prefix: str = ""  # "1.2.3" when the heading was numbered; used by
                                # hierarchy builder for depth inference.


# Side-channel for the worker/indexing.py call site. Stored per-thread so
# concurrent ingest jobs don't trample each other.
_LAST_CLASSIFICATION = threading.local()


def _set_last(confidence: float, canonical_label: str = "", raw_text: str = "") -> None:
    _LAST_CLASSIFICATION.confidence = float(confidence or 0.0)
    _LAST_CLASSIFICATION.canonical_label = str(canonical_label or "")
    _LAST_CLASSIFICATION.raw_text = str(raw_text or "")


def was_last_classification_confident() -> bool:
    """True iff the most recent detect_primary_section() returned a heading
    whose classifier confidence was at or above the accept threshold.

    Threading: per-thread, so two parallel ingest workers don't pollute
    each other's state."""
    conf = float(getattr(_LAST_CLASSIFICATION, "confidence", 0.0) or 0.0)
    return conf >= ACCEPT_CONFIDENCE


def last_classification_label() -> str:
    """Canonical label of the most recent detect_primary_section() result,
    or "" if no confident match. Used by callers (e.g. worker/indexing.py)
    that need to dispatch to label-aware cleanup."""
    return str(getattr(_LAST_CLASSIFICATION, "canonical_label", "") or "")


def last_classification_raw_text() -> str:
    """Raw heading text of the most recent detect_primary_section() result.
    Same as the function's return value but available later if the caller
    didn't capture it."""
    return str(getattr(_LAST_CLASSIFICATION, "raw_text", "") or "")


def _surrounding_context(text: str, line_index: int, window: int = 3) -> str:
    """Return the few lines around `line_index` joined with newlines.
    Used as the LLM-validator's context window so the model sees what
    comes before and after the candidate, not just the candidate itself."""
    lines = text.splitlines()
    lo = max(0, line_index - window)
    hi = min(len(lines), line_index + window + 1)
    return "\n".join(lines[lo:hi])


def _drop_repeated_boilerplate(
    detections: list[SectionDetection],
    classified_all: list[ClassifiedCandidate],
) -> list[SectionDetection]:
    """Drop candidates whose raw text repeats across the document.

    Page headers / footers (e.g. "Amin Sharif - CV", "Page 1 of 4",
    running titles) are emitted by the candidate extractor on every page.
    Any genuine section heading appears at most once. So if the same
    normalized text occurs >=2 times in the detection list, every copy is
    page boilerplate and should be removed. Prototype-matched detections
    (e.g. "Abstract", "References") are exempt — those names are domain
    landmarks, not page furniture, even when a malformed PDF emits them
    twice. Purely structural rule, no per-corpus tuning.
    """
    if not detections:
        return detections
    proto_match = {
        id(c): c.is_prototype_match for c in classified_all
    }
    counts: dict[str, int] = {}
    for det in detections:
        key = det.raw_text.strip().lower()
        counts[key] = counts.get(key, 0) + 1
    filtered: list[SectionDetection] = []
    for det in detections:
        key = det.raw_text.strip().lower()
        if counts.get(key, 0) >= 2:
            # Repeated text — keep ONLY if it's a confident prototype hit.
            # Find the matching ClassifiedCandidate by line_index+raw_text.
            keep = any(
                c.is_prototype_match
                and c.candidate.line_index == det.line_index
                and c.candidate.raw_text == det.raw_text
                for c in classified_all
            )
            if not keep:
                continue
        filtered.append(det)
    return filtered


def _drop_bullet_list_clusters(
    detections: list[SectionDetection],
    classified_all: list[ClassifiedCandidate],
    cluster_window: int = 12,
    cluster_min: int = 3,
) -> list[SectionDetection]:
    """Drop title_case detections that cluster into a bullet-list pattern.

    A CV's "Technical Skills" section emits short title-case lines for
    every sub-bullet ("Vector Databases", "Visual Studio", "MS SQL
    Server"). Each line passes the structural-confidence gate alone but
    none of them are real section headings — they're list items inside
    "Technical Skills". When 3+ such weak title_case detections sit
    within ~12 lines of each other AND none matched a prototype concept,
    the cluster is a bullet list, not a heading run, so we drop them all.
    Prototype-matched detections in the window are kept (they ARE real
    headings even if surrounded by bullets).
    """
    if not detections:
        return detections
    # Index for fast prototype-match lookup (by line+raw_text).
    proto = {
        (c.candidate.line_index, c.candidate.raw_text): c.is_prototype_match
        for c in classified_all
    }
    weak_kinds = {"title_case", "isolated_short", "all_caps"}
    filtered: list[SectionDetection] = []
    n = len(detections)
    for i, det in enumerate(detections):
        is_weak = det.surface_kind in weak_kinds and not proto.get(
            (det.line_index, det.raw_text), False
        )
        if not is_weak:
            filtered.append(det)
            continue
        # Count weak detections within `cluster_window` lines around this one.
        cluster = 0
        for j in range(n):
            other = detections[j]
            if abs(other.line_index - det.line_index) > cluster_window:
                continue
            if other.surface_kind in weak_kinds and not proto.get(
                (other.line_index, other.raw_text), False
            ):
                cluster += 1
        if cluster >= cluster_min:
            # This detection is one of a cluster — drop it.
            continue
        filtered.append(det)
    return filtered


def detect_sections(text: str) -> list[SectionDetection]:
    """Return ALL detected section headings in `text`, in line order.

    Phase 1 (embedding classifier) handles confident accepts and clear
    rejects. Phase 4 (LLM validator) handles the uncertain band when
    SECTION_LLM_VALIDATION_ENABLED=true — uncertain candidates are
    batched into a single LLM call to amortize round-trip cost.
    """
    if not text:
        return []
    candidates = extract_candidates(text)
    if not candidates:
        return []

    # First pass: cheap embedding classifier.
    detections: list[SectionDetection] = []
    uncertain: list[tuple[int, HeadingCandidate]] = []  # (candidate_index, cand)
    classified_all: list[ClassifiedCandidate] = []
    for cand in candidates:
        result = classify(cand)
        classified_all.append(result)
        if result.canonical_label:
            detections.append(SectionDetection(
                line_index=cand.line_index,
                raw_text=cand.raw_text,
                canonical_label=result.canonical_label,
                confidence=result.confidence,
                surface_kind=cand.surface_kind,
                numbering_prefix=cand.numbering_prefix,
            ))
            continue
        # No canonical_label means classify() rejected it — but maybe it's
        # in the uncertain band rather than the clear-reject band.
        if is_uncertain(result.confidence):
            uncertain.append((len(classified_all) - 1, cand))

    # Second pass: LLM validation for the uncertain ones (Phase 4).
    # Off by default; the validator returns empty results when disabled.
    if uncertain and llm_validator.is_enabled():
        contexts = [
            (cand, _surrounding_context(text, cand.line_index))
            for _idx, cand in uncertain
        ]
        validated = llm_validator.validate_batch(
            contexts, accept_confidence=ACCEPT_CONFIDENCE,
        )
        for (idx, cand), v in zip(uncertain, validated):
            if not v.canonical_label:
                continue
            detections.append(SectionDetection(
                line_index=cand.line_index,
                raw_text=cand.raw_text,
                canonical_label=v.canonical_label,
                confidence=v.confidence,
                surface_kind=cand.surface_kind,
                numbering_prefix=cand.numbering_prefix,
            ))
        # Re-sort by line_index so detect_primary_section gets the
        # earliest-confident heading even if it came from Phase 4.
        detections.sort(key=lambda d: (d.line_index, -d.confidence))

    # Post-filter: kill page boilerplate and bullet-list clusters. These
    # operate on the COMBINED detection list (Phase 1 + Phase 4) so an
    # LLM-validated heading that happens to also be a page header is still
    # treated like one. Both filters are purely structural — they look at
    # repetition counts and density, not at any per-corpus keyword list.
    detections = _drop_repeated_boilerplate(detections, classified_all)
    detections = _drop_bullet_list_clusters(detections, classified_all)

    return detections


def detect_primary_section(text: str) -> str:
    """Return the raw heading text of the most relevant section in `text`,
    or "" if none. Backwards-compatible drop-in for the old
    `_extract_section_from_text` in worker/indexing.py."""
    detections = detect_sections(text)
    if not detections:
        # Try once more without the confidence gate, picking the highest-
        # confidence candidate even if below ACCEPT — gives the side-
        # channel something to report so the caller can fall back to
        # upstream metadata when the heading was weak.
        all_candidates = extract_candidates(text)
        if not all_candidates:
            _set_last(0.0)
            return ""
        scored = [classify(c) for c in all_candidates]
        scored.sort(key=lambda x: x.confidence, reverse=True)
        best = scored[0] if scored else None
        if best is None or best.confidence == 0.0:
            _set_last(0.0)
            return ""
        # Return the raw text of the best low-confidence guess so the old
        # call sites still get *something* — but record low confidence so
        # the side-channel reports it.
        _set_last(
            best.confidence,
            canonical_label=best.canonical_label,
            raw_text=best.candidate.raw_text,
        )
        return best.candidate.raw_text or ""

    # Among accepted detections, the one nearest the start of the text
    # represents where the section BEGINS. That's what worker/indexing.py
    # historically used: section_path = "what section is this block in".
    best = min(detections, key=lambda d: (d.line_index, -d.confidence))
    _set_last(
        best.confidence,
        canonical_label=best.canonical_label,
        raw_text=best.raw_text,
    )
    return best.raw_text
