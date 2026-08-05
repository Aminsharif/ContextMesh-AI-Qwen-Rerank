"""Phase 4: LLM validation for low-confidence section-heading candidates.

When the embedding classifier returns a confidence in the uncertain band
(REJECT <= conf < ACCEPT, default 0.40-0.55), we ask an LLM to decide:
"is this line a section heading, and if so what canonical concept?"
This catches non-canonical-but-real headings — "Materials and Methods",
"Experimental Setup", "Performance Analysis" — that the small embedding
prototype set wouldn't match strongly on its own.

Cost control:
  - Off by default. Enable with env SECTION_LLM_VALIDATION_ENABLED=true.
  - Process-wide LRU cache keyed by (candidate_text, surrounding_context_hash).
    The same heading recurring across many docs costs once.
  - Batches multiple uncertain candidates into ONE LLM call when called via
    `validate_batch()` — amortizes round-trip cost.
  - Hard timeout per call so a slow LLM never blocks an ingest.

Returns the canonical_label the classifier should accept (or "" to keep
rejecting). The confidence value returned is fixed at the ACCEPT threshold —
LLM doesn't give us a calibrated probability, just a boolean+label.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import re
from collections import OrderedDict
from dataclasses import dataclass

from app.ingest.section_detection.candidates import HeadingCandidate

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return os.getenv("SECTION_LLM_VALIDATION_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


def _llm_model_name() -> str:
    # Default to the same model the agent uses for cheap classification calls.
    return os.getenv("SECTION_LLM_VALIDATOR_MODEL", "llama-3.3-70b-versatile").strip()


_TIMEOUT_SECONDS = float(os.getenv("SECTION_LLM_VALIDATOR_TIMEOUT", "8.0"))
_CACHE_MAX = int(os.getenv("SECTION_LLM_VALIDATOR_CACHE_MAX", "2048"))


@dataclass
class LLMValidation:
    canonical_label: str   # "" if LLM said "not a heading" or call failed
    confidence: float      # fixed at the classifier's ACCEPT threshold when accepted


# Process-wide cache. Same structure pattern as CachingEmbeddings.
_CACHE_LOCK = threading.Lock()
_CACHE: OrderedDict[str, LLMValidation] = OrderedDict()
_HITS = 0
_MISSES = 0


def _cache_get(key: str) -> LLMValidation | None:
    global _HITS, _MISSES
    with _CACHE_LOCK:
        v = _CACHE.get(key)
        if v is None:
            _MISSES += 1
            return None
        _CACHE.move_to_end(key)
        _HITS += 1
        return v


def _cache_put(key: str, value: LLMValidation) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = value
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


def cache_stats() -> dict[str, int]:
    with _CACHE_LOCK:
        return {"size": len(_CACHE), "hits": _HITS, "misses": _MISSES}


def _cache_key(candidate_text: str, surrounding_context: str) -> str:
    h = hashlib.sha256()
    h.update(str(candidate_text or "").encode("utf-8"))
    h.update(b"\x00")
    h.update(str(surrounding_context or "")[:512].encode("utf-8"))
    return h.hexdigest()


_SYSTEM_PROMPT = (
    "You are a document-structure classifier. Given a candidate heading "
    "line and the few lines around it, decide:\n"
    "  1. Is the candidate a section heading?\n"
    "  2. If yes, derive a short snake_case label from the heading text "
    "(e.g. 'professional_experience', 'introduction', 'skills').\n\n"
    'Respond with strict JSON: {"is_heading": true|false, "label": "<snake_case_label or none>"}\n'
    "Use 'none' when the line is NOT a heading."
)


def _user_prompt(candidate_text: str, surrounding_context: str) -> str:
    return (
        f"CANDIDATE LINE: {candidate_text!r}\n\n"
        f"SURROUNDING CONTEXT (a few lines before/after):\n{surrounding_context}\n\n"
        "Respond with strict JSON only."
    )


def _user_prompt_batch(items: list[tuple[str, str]]) -> str:
    """Build a single user message asking about N candidates at once."""
    lines = [
        "Classify each numbered candidate. Respond with a JSON object mapping each "
        'candidate index (as string) to {"is_heading": bool, "label": "<concept|none>"}.\n'
    ]
    for i, (cand, ctx) in enumerate(items):
        lines.append(f"--- candidate #{i} ---")
        lines.append(f"line: {cand!r}")
        lines.append(f"surrounding:\n{ctx}\n")
    lines.append('Reply ONLY with: {"0": {...}, "1": {...}, ...}')
    return "\n".join(lines)


def _parse_response_json(text: str) -> dict:
    """Extract the first JSON object from `text`. Tolerant of preamble/postamble
    chatter that some models add despite being told to be strict."""
    if not text:
        return {}
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


def _coerce_label(raw: str) -> str:
    """Normalise the LLM-returned label to a valid snake_case string.

    Accepts any non-empty label the LLM returns (fully dynamic) rather
    than restricting to a static set.  Only rejects 'none' and empty.
    """
    import re as _re
    label = str(raw or "").strip().lower()
    if not label or label == "none":
        return ""
    # Normalise to clean snake_case
    cleaned = _re.sub(r"[^a-z0-9\s]", "", label)
    cleaned = _re.sub(r"\s+", "_", cleaned.strip())
    return cleaned[:80] if cleaned else ""


def _call_llm(messages: list, timeout_seconds: float) -> str:
    """Invoke the chat model and return its text. Returns "" on any failure
    so the caller can fall back to "reject" without crashing the ingest."""
    try:
        # Late import: don't pay LLM-stack import cost for jobs that never
        # hit the uncertain band.
        from app.agent.utils import load_chat_model
        model = load_chat_model(_llm_model_name())
        # Most LangChain chat models accept a list of (role, content) tuples.
        # Use .invoke() with a hard timeout via asyncio when available.
        result = model.invoke(messages, config={"timeout": timeout_seconds})
        return str(getattr(result, "content", "") or "")
    except Exception:
        logger.warning("section_llm_validator.call_failed", exc_info=True)
        return ""


def validate(
    candidate: HeadingCandidate,
    surrounding_context: str,
    accept_confidence: float,
) -> LLMValidation:
    """Validate a single uncertain candidate. Cached. Returns LLMValidation
    with empty label if the LLM rejects it or the call fails."""
    if not is_enabled():
        return LLMValidation(canonical_label="", confidence=0.0)

    key = _cache_key(candidate.raw_text, surrounding_context)
    hit = _cache_get(key)
    if hit is not None:
        return hit

    messages = [
        ("system", _SYSTEM_PROMPT),
        ("human", _user_prompt(candidate.raw_text, surrounding_context)),
    ]
    raw = _call_llm(messages, _TIMEOUT_SECONDS)
    parsed = _parse_response_json(raw)
    label = ""
    if parsed.get("is_heading") is True:
        label = _coerce_label(parsed.get("label"))
    result = LLMValidation(
        canonical_label=label,
        confidence=float(accept_confidence) if label else 0.0,
    )
    _cache_put(key, result)
    return result


def validate_batch(
    candidates_with_context: list[tuple[HeadingCandidate, str]],
    accept_confidence: float,
) -> list[LLMValidation]:
    """Validate up to N uncertain candidates in a single LLM round-trip.

    Returns one LLMValidation per input, in order. Falls back to per-item
    rejection on parse failure.
    """
    if not is_enabled() or not candidates_with_context:
        return [LLMValidation(canonical_label="", confidence=0.0) for _ in candidates_with_context]

    # Cache lookup first; only batch the misses to the LLM.
    out: list[LLMValidation | None] = [None] * len(candidates_with_context)
    miss_indices: list[int] = []
    miss_payload: list[tuple[str, str]] = []
    for i, (cand, ctx) in enumerate(candidates_with_context):
        key = _cache_key(cand.raw_text, ctx)
        hit = _cache_get(key)
        if hit is not None:
            out[i] = hit
        else:
            miss_indices.append(i)
            miss_payload.append((cand.raw_text, ctx))

    if miss_payload:
        messages = [
            ("system", _SYSTEM_PROMPT),
            ("human", _user_prompt_batch(miss_payload)),
        ]
        raw = _call_llm(messages, _TIMEOUT_SECONDS)
        parsed = _parse_response_json(raw)
        for batch_idx, orig_idx in enumerate(miss_indices):
            payload_for_idx = parsed.get(str(batch_idx)) or {}
            label = ""
            if isinstance(payload_for_idx, dict) and payload_for_idx.get("is_heading") is True:
                label = _coerce_label(payload_for_idx.get("label"))
            result = LLMValidation(
                canonical_label=label,
                confidence=float(accept_confidence) if label else 0.0,
            )
            out[orig_idx] = result
            cand = candidates_with_context[orig_idx][0]
            ctx = candidates_with_context[orig_idx][1]
            _cache_put(_cache_key(cand.raw_text, ctx), result)

    return [r if r is not None else LLMValidation(canonical_label="", confidence=0.0) for r in out]
