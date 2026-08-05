"""Hybrid section-heading classifier: structural signals + optional prototype enrichment.

Two-phase acceptance logic:

  Phase A - Structural confidence
      Every HeadingCandidate already carries a surface_kind (markdown,
      all_caps, title_case, ...) and isolation_score from the candidate
      extractor.  These are strong, domain-agnostic signals: a line
      formatted as "# Foo" or "FOO BAR" flanked by blank lines is almost
      certainly a heading regardless of domain.  We compute a confidence
      score from these signals alone.

  Phase B - Prototype cosine (optional enrichment)
      When the heading also matches a known concept centroid (from
      prototypes.py) above the accept threshold, we prefer the
      prototype's canonical label.  This gives nicer labels for documents
      whose domain we know (academic papers, technical manuals) but is
      NOT required for acceptance.

  Decision: accept if  max(structural_conf, prototype_cosine)  >=  ACCEPT.
      - Prototype matched  ->  canonical_label = prototype label
      - Structure only     ->  canonical_label = normalized raw text
      - Neither            ->  rejected (canonical_label = "")

This makes the classifier fully dynamic: ANY heading in ANY domain is
recognised as long as its formatting is heading-like.  No need to
enumerate every possible section name in a static dictionary.
"""

from __future__ import annotations

import logging
import math
import os
import re
import threading
from dataclasses import dataclass

from app.ingest.section_detection.candidates import HeadingCandidate
from app.ingest.section_detection.prototypes import PROTOTYPE_CONCEPTS

logger = logging.getLogger(__name__)

# Confidence policy. Tunable via env without code changes.
ACCEPT_CONFIDENCE = float(os.getenv("SECTION_CLASSIFIER_ACCEPT", "0.55"))
REJECT_CONFIDENCE = float(os.getenv("SECTION_CLASSIFIER_REJECT", "0.40"))


@dataclass
class ClassifiedCandidate:
    candidate: HeadingCandidate
    canonical_label: str       # "" when rejected
    confidence: float          # best of structural / prototype confidence
    is_prototype_match: bool = False  # True when label came from a known concept


# Module-level state. Lazy init so import is free; first classify() call
# pays the centroid-build cost.
_LOCK = threading.Lock()
_CENTROIDS: dict[str, list[float]] | None = None
_EMBED_DIM: int | None = None
_EMBEDDING_MODEL = None


# -- vector math --------------------------------------------------------

def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _mean(vecs: list[list[float]]) -> list[float]:
    n = len(vecs)
    if n == 0:
        return []
    dim = len(vecs[0])
    out = [0.0] * dim
    for v in vecs:
        for i in range(dim):
            out[i] += v[i]
    return [x / n for x in out]


def _cosine(a: list[float], b: list[float]) -> float:
    # Both inputs are L2-normalized so cosine == dot product.
    return sum(x * y for x, y in zip(a, b))


# -- embedding model / centroids ----------------------------------------

def _get_embedding_model():
    """Resolve the embedding model once and cache it for the process."""
    global _EMBEDDING_MODEL
    if _EMBEDDING_MODEL is not None:
        return _EMBEDDING_MODEL
    # Late import: avoids loading the embedding model at module-import time
    # for callers (tests, lint runs) that never touch classify().
    from app.core.database import SessionLocal
    from app.ingest.embeddings import get_embeddings_model
    db = SessionLocal()
    try:
        _EMBEDDING_MODEL = get_embeddings_model(db)
    finally:
        db.close()
    return _EMBEDDING_MODEL


def _build_centroids() -> dict[str, list[float]]:
    """Embed every prototype phrase, average per concept, L2-normalize."""
    model = _get_embedding_model()

    flat_phrases: list[str] = []
    concept_slices: list[tuple[str, slice]] = []
    cursor = 0
    for concept, phrases in PROTOTYPE_CONCEPTS.items():
        if not phrases:
            continue
        concept_slices.append((concept, slice(cursor, cursor + len(phrases))))
        flat_phrases.extend(phrases)
        cursor += len(phrases)

    # One batched embed call so we share the model warm-up cost across
    # all prototypes.
    raw = model.embed_documents(flat_phrases)
    if not raw:
        raise RuntimeError(
            "Section classifier: embedding model returned no vectors for prototypes"
        )

    centroids: dict[str, list[float]] = {}
    for concept, sl in concept_slices:
        slice_vecs = list(raw[sl])
        if not slice_vecs:
            continue
        centroid = _normalize(_mean(slice_vecs))
        centroids[concept] = centroid

    logger.info(
        "section_classifier.centroids_built  concepts=%d  embed_dim=%d",
        len(centroids),
        len(next(iter(centroids.values()))) if centroids else 0,
    )
    return centroids


def _ensure_centroids() -> dict[str, list[float]]:
    global _CENTROIDS, _EMBED_DIM
    if _CENTROIDS is not None:
        return _CENTROIDS
    with _LOCK:
        if _CENTROIDS is None:
            _CENTROIDS = _build_centroids()
            _EMBED_DIM = (
                len(next(iter(_CENTROIDS.values()))) if _CENTROIDS else 0
            )
        return _CENTROIDS


def _embed_query(text: str) -> list[float]:
    model = _get_embedding_model()
    vec = model.embed_query(str(text or ""))
    return _normalize(list(vec)) if vec else []


# -- structural confidence (domain-agnostic) ----------------------------

def _structural_confidence(candidate: HeadingCandidate) -> float:
    """Score heading likelihood from structural signals alone.

    Strong formatting cues (markdown #, === wrapping, numbered prefixes)
    produce high confidence.  Weaker cues (title case, all-caps, short
    isolated lines) produce lower confidence that requires good isolation
    AND reasonable word count to exceed the accept threshold.

    This allows the classifier to accept headings that don't match ANY
    known prototype — the structural pattern alone is sufficient evidence
    that the line is a section heading.
    """
    base: float = {
        "markdown":       0.85,
        "wrapped":        0.85,
        "numbered":       0.80,
        "leading_number": 0.75,
        "all_caps":       0.55,
        "title_case":     0.45,
        "isolated_short": 0.35,
    }.get(candidate.surface_kind, 0.30)

    # Isolation boost: headings flanked by blank lines deserve more credit.
    isolation_boost = candidate.isolation_score * 0.15

    # Word-count boost for all_caps and title_case: real section headings
    # are typically 2+ words ("Professional Experience", "Technical Skills").
    # Single-word or fragment all-caps like "NET MVC" or "BIZNESS ARCADE"
    # from PDF line breaks should not be accepted without strong isolation.
    text = (candidate.raw_text or "").strip()
    word_count = len(text.split())
    if candidate.surface_kind in ("all_caps", "title_case"):
        if word_count >= 2:
            base += 0.05  # 2+ words = more likely a real heading

    # Weak-typography sanity gate: title_case / isolated_short candidates
    # without reasonable isolation are almost always list items inside a
    # bulleted region (e.g. "Vector Databases", "Visual Studio" inside a
    # CV's Technical Skills section). The structural signal alone is too
    # noisy to accept them. Require isolation_score >= 0.4 — meaning at
    # least one adjacent blank line OR no terminal punctuation — so a
    # bullet line that flows directly into the next bullet stays rejected.
    # Real headings always have at least one neighboring blank line.
    if candidate.surface_kind in ("title_case", "isolated_short"):
        if candidate.isolation_score < 0.4:
            return 0.0  # hard reject; let prototype cosine carry it if real

    return min(1.0, base + isolation_boost)


def _normalize_to_label(text: str) -> str:
    """Convert raw heading text to a snake_case canonical label.

    Used when a heading is structurally confident but doesn't match any
    known prototype - the heading's own text becomes the label.  This
    makes the system fully dynamic: ANY heading text is accepted without
    needing a corresponding entry in prototypes.py.
    """
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", "", (text or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned.strip()).lower()
    return cleaned[:80] if cleaned else ""


# -- main classify entry point ------------------------------------------

def classify(candidate: HeadingCandidate) -> ClassifiedCandidate:
    """Return the best-matching canonical label + confidence for candidate.

    Two-phase acceptance:
      1. Prototype cosine: if the heading matches a known concept centroid
         above ACCEPT_CONFIDENCE, use the prototype's canonical label.
      2. Structural confidence: if no prototype matches but the candidate's
         structural signals (surface_kind, isolation_score) are strong
         enough, accept with a normalised version of the raw text as label.

    This removes the old requirement that every heading must match a
    predefined prototype - structurally obvious headings are accepted
    regardless of domain.
    """
    text = (candidate.raw_text or "").strip()
    if not text:
        return ClassifiedCandidate(
            candidate=candidate, canonical_label="", confidence=0.0
        )

    # -- Phase A: structural confidence (always available) --
    struct_conf = _structural_confidence(candidate)

    # -- Phase B: prototype cosine (optional enrichment) --
    proto_label = ""
    proto_score = 0.0

    centroids = _ensure_centroids()
    if centroids:
        qvec = _embed_query(text)
        if qvec:
            for label, centroid in centroids.items():
                score = _cosine(qvec, centroid)
                if score > proto_score:
                    proto_score = score
                    proto_label = label

    # Surface-kind boosts applied to prototype score only.
    surface_boost = {
        "markdown": 0.05,
        "wrapped": 0.05,
        "numbered": 0.03,
        "leading_number": 0.03,
        "all_caps": 0.02,
        "title_case": 0.02,
        "isolated_short": 0.0,
    }.get(candidate.surface_kind, 0.0)
    boosted_proto = min(1.0, max(0.0, proto_score + surface_boost))

    # -- Decision --
    # Prefer prototype match when available (gives canonical labels).
    # Fall back to structural acceptance for unknown domains.
    if boosted_proto >= ACCEPT_CONFIDENCE:
        return ClassifiedCandidate(
            candidate=candidate,
            canonical_label=proto_label,
            confidence=boosted_proto,
            is_prototype_match=True,
        )

    if struct_conf >= ACCEPT_CONFIDENCE:
        return ClassifiedCandidate(
            candidate=candidate,
            canonical_label=_normalize_to_label(text),
            confidence=struct_conf,
            is_prototype_match=False,
        )

    # Neither signal is strong enough.
    best_conf = max(boosted_proto, struct_conf)
    return ClassifiedCandidate(
        candidate=candidate,
        canonical_label="",
        confidence=best_conf,
    )


def is_uncertain(confidence: float) -> bool:
    """Phase 2 hook: candidates in this band would go to LLM validation."""
    return REJECT_CONFIDENCE <= confidence < ACCEPT_CONFIDENCE
