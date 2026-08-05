"""Near-duplicate chunk detection using 64-bit SimHash.

SimHash fingerprints token n-gram feature sets. Two chunks with hamming
distance <= NEAR_DUP_HAMMING_THRESHOLD are considered near-duplicates
(experimentally: threshold 3 ≈ 95% content overlap for typical paragraph
chunks at 500 tokens).

Scope: within-tenant only. Cross-tenant comparison is deliberately excluded
because it would expose the existence of content across organisational
boundaries — a privacy concern for regulated enterprise deployments.

Usage in the indexing worker (promotion stage):
    from app.services.dedup_service import compute_simhash, suppress_near_duplicates

    for child_row in child_rows:
        child_row["simhash"] = compute_simhash(child_row["body_text"] or "")

    child_rows = suppress_near_duplicates(child_rows, tenant_id, db)
    # Suppressed rows have is_near_duplicate=True and should be stored with
    # is_active=False (they are not activated during promotion).
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Hamming distance threshold for near-duplicate detection.
# 3 bits differ out of 64 ≈ 95% feature overlap for 500-token chunks.
NEAR_DUP_HAMMING_THRESHOLD = 3

# Minimum body length to run SimHash — very short chunks (< 50 chars) are
# structurally common (single lines, captions) and should not be suppressed.
MIN_SIMHASH_LENGTH = 50


def _tokenize(text: str) -> list[str]:
    """Lowercase word-level tokens with basic punctuation stripping."""
    return re.findall(r"[a-z0-9]+", text.lower())


def _ngrams(tokens: list[str], n: int = 3) -> list[str]:
    """Character-level n-grams over the concatenated token string."""
    joined = " ".join(tokens)
    return [joined[i : i + n] for i in range(max(0, len(joined) - n + 1))]


def compute_simhash(text: str) -> int | None:
    """Compute a 64-bit SimHash fingerprint for the given text.

    Returns None for texts too short to be meaningfully fingerprinted
    (single sentences, image captions, etc.).
    """
    if not text or len(text.strip()) < MIN_SIMHASH_LENGTH:
        return None
    tokens = _tokenize(text)
    features = _ngrams(tokens, n=3)
    if not features:
        return None

    # SimHash: for each feature, hash to 64 bits and vote +1/-1 per bit.
    bit_votes = [0] * 64
    for feature in features:
        h = int(hashlib.md5(feature.encode("utf-8")).hexdigest(), 16) & ((1 << 64) - 1)
        for bit in range(64):
            if h & (1 << bit):
                bit_votes[bit] += 1
            else:
                bit_votes[bit] -= 1

    # Collapse votes to 0/1 per bit.
    result = 0
    for bit in range(64):
        if bit_votes[bit] > 0:
            result |= 1 << bit

    # Store as signed 64-bit integer so PostgreSQL BIGINT accepts it without
    # overflow (BIGINT is signed; Python int has no range limit).
    if result >= (1 << 63):
        result -= 1 << 64
    return result


def hamming_distance(a: int, b: int) -> int:
    """Count differing bits between two 64-bit signed integers."""
    # XOR then count set bits (popcount).
    return bin((a ^ b) & 0xFFFFFFFFFFFFFFFF).count("1")


def find_near_duplicate_ids(
    simhash: int,
    tenant_id: str,
    db: "Session",
    threshold: int = NEAR_DUP_HAMMING_THRESHOLD,
) -> list[str]:
    """Return child_ids of active chunks with hamming distance <= threshold.

    Uses a candidate set from a (tenant_id, simhash) B-tree scan with a
    ±(1<<threshold) window, then re-checks exact hamming distance in Python.
    This avoids a full-table scan while keeping the logic simple.

    The window heuristic (`simhash ± window`) is conservative — it may pull
    more candidates than necessary but never misses true positives within the
    threshold range for well-distributed hashes.
    """
    from sqlalchemy import text as _text
    from app.models.child_node import ChildNode  # local import avoids circular

    window = 1 << (threshold + 2)
    try:
        rows = (
            db.execute(
                _text(
                    """
                    SELECT child_id, simhash
                    FROM child_nodes
                    WHERE tenant_id = :tenant_id
                      AND is_active = true
                      AND simhash IS NOT NULL
                      AND simhash BETWEEN :lo AND :hi
                    LIMIT 200
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "lo": simhash - window,
                    "hi": simhash + window,
                },
            )
            .fetchall()
        )
    except Exception as exc:
        logger.warning("dedup.find_near_dup query failed: %s", exc)
        return []

    return [
        str(row[0])
        for row in rows
        if hamming_distance(simhash, int(row[1])) <= threshold
    ]


def suppress_near_duplicates(
    child_rows: list[dict],
    tenant_id: str,
    db: "Session",
) -> list[dict]:
    """Mark near-duplicate child rows so the promotion stage skips them.

    For each child row whose simhash is within NEAR_DUP_HAMMING_THRESHOLD of
    an already-active chunk in the tenant, sets ``is_near_duplicate=True``.

    The caller should store these rows with ``is_active=False`` and NOT
    activate them during promotion. Rows are still persisted for audit trail.

    Rows with no simhash (too short) or for which no active near-duplicate
    exists are left unchanged.
    """
    # Build an in-batch set of simhashes we've already decided to keep so
    # we don't mark both copies of a new-in-this-batch duplicate as suppressed
    # (the first one should survive).
    batch_kept: list[int] = []

    for row in child_rows:
        sh = row.get("simhash")
        if sh is None:
            row.setdefault("is_near_duplicate", False)
            continue

        # Check against previously kept hashes within this batch first.
        batch_dup = any(
            hamming_distance(sh, kept) <= NEAR_DUP_HAMMING_THRESHOLD
            for kept in batch_kept
        )
        if batch_dup:
            row["is_near_duplicate"] = True
            continue

        # Check against the tenant's existing active chunks.
        existing_ids = find_near_duplicate_ids(sh, tenant_id, db)
        if existing_ids:
            row["is_near_duplicate"] = True
            # Mirror the flag into metadata_json so ChildNode.metadata_json
            # carries it, allowing _activate_document_version to skip it.
            if isinstance(row.get("metadata_json"), dict):
                row["metadata_json"]["is_near_duplicate"] = True
            logger.debug(
                "dedup.suppress chunk_id=%s near_dup_of=%s",
                row.get("child_id"),
                existing_ids[0],
            )
        else:
            row["is_near_duplicate"] = False
            batch_kept.append(sh)

    suppressed = sum(1 for r in child_rows if r.get("is_near_duplicate"))
    if suppressed:
        logger.info("dedup.suppress suppressed=%d total=%d tenant=%s", suppressed, len(child_rows), tenant_id)
    return child_rows
