"""Section detection pipeline: heuristic candidates + embedding classifier.

Replaces the old hardcoded whitelist (`{Abstract, Introduction, ...}`) with
a generalizable pipeline:

  Raw text
    -> [1] Candidate detection  (structural heuristics: headings, all-caps,
                                  numbering, isolation — NO content keywords)
    -> [2] Semantic classification (embedding cosine vs canonical concept
                                    centroids; one cosine query per candidate)
    -> [3] Hierarchy builder    (caller's responsibility — uses the
                                  ordered list of detections)

LLM-validation pass (Phase 2 in design doc) is NOT in this version. When the
classifier is uncertain, the candidate is rejected. That keeps ingest cost
predictable and avoids per-doc LLM round-trips during initial rollout.

Entry points:
    detect_primary_section(text) -> str
        Returns the raw_text of the most relevant section heading found in
        `text`, or "" if none. Backwards-compatible drop-in for the old
        `_extract_section_from_text` in worker/indexing.py.

    detect_sections(text) -> list[SectionDetection]
        Returns ALL detected headings with their canonical labels +
        confidence scores. For callers that want the structure.

    was_last_classification_confident() -> bool
        Side-channel from the most recent detect_primary_section() call —
        lets the caller know whether the returned section name was a
        high-confidence semantic match (and should therefore override any
        upstream metadata) vs a marginal heuristic guess.
"""

from app.ingest.section_detection.cleanup import clean_section_content  # noqa: F401
from app.ingest.section_detection.hierarchy import (  # noqa: F401
    HierarchySection,
    build_hierarchy,
    section_text,
)
from app.ingest.section_detection.pipeline import (  # noqa: F401
    SectionDetection,
    detect_primary_section,
    detect_sections,
    last_classification_label,
    last_classification_raw_text,
    was_last_classification_confident,
)
