"""Hierarchy builder: turn flat detected sections into a section tree.

Phase 5 of the section-detection pipeline. Consumes the line-indexed
SectionDetection list from `detect_sections()` and produces:

  * Per-section text spans (one HierarchySection per detected heading,
    bounded by the next heading at the same-or-shallower depth).
  * Parent-child links between sections inferred from numeric depth
    (e.g. "1.2.3" is a child of "1.2", which is a child of "1").
  * Document-anchor (synthetic root) for any text BEFORE the first
    detected heading — caller decides how to handle that.

This is a pure transform — no DB, no embeddings, no I/O. It's the data
layer the worker can use to build cleaner parent_nodes (each parent =
one detected section's content) instead of the current fixed-size
splitter approach. The current ingest doesn't use this yet — it still
chunks by character count and bolts on section_path. Phase 5 lays the
foundation; future ingest rewrite will switch over.

Why we shipped this BEFORE rewriting the ingest:
  * A separate, testable component is easier to reason about.
  * The existing ingest path keeps working unchanged.
  * When the ingest rewrite lands, it imports HierarchySection and is
    done — no architectural blockers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ingest.section_detection.pipeline import (
    SectionDetection,
    detect_sections,
)


_NUMBERING_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,5})[\)\.\-:]?\s+(.*)$")


@dataclass
class HierarchySection:
    """One node in the section tree.

    `start_line` and `end_line` are inclusive/exclusive line indices into
    the original text — the section's body is `text.splitlines()[start:end]`.
    `depth` is 1 for top-level sections; 2/3/... for sub-sections inferred
    from numeric prefixes ("1.2.3" -> depth 3).
    `parent_index` is the position in the flat sections list of this node's
    parent, or -1 for top-level.
    """
    raw_heading: str
    canonical_label: str
    confidence: float
    start_line: int
    end_line: int
    depth: int
    parent_index: int = -1
    children_indices: list[int] = field(default_factory=list)


def _depth_from_prefix(numbering_prefix: str) -> int:
    """Compute depth from a numbering prefix like '1.2.3' -> 3."""
    if not numbering_prefix:
        return 1
    return numbering_prefix.count(".") + 1


def _depth_from_heading(raw_heading: str) -> int:
    """Fallback when no numbering_prefix was captured: parse the heading
    text itself. '1.2.3 Foo' -> 3, plain heading -> 1."""
    if not raw_heading:
        return 1
    m = _NUMBERING_RE.match(raw_heading)
    if not m:
        return 1
    return m.group(1).count(".") + 1


def build_hierarchy(text: str) -> list[HierarchySection]:
    """Run section detection on `text` and return the flat hierarchy list,
    in line-order, with parent_index/children_indices populated.

    The list is flat (not a tree) because the ingest worker iterates it
    linearly anyway — building a true tree would just force an unparse step.
    Callers that want tree shape can walk `parent_index` themselves.
    """
    if not text:
        return []
    detections = detect_sections(text)
    if not detections:
        return []

    detections = sorted(detections, key=lambda d: d.line_index)
    total_lines = len(text.splitlines())

    sections: list[HierarchySection] = []
    for i, d in enumerate(detections):
        start = d.line_index
        # End of this section's body is the next heading's line, or end of doc.
        if i + 1 < len(detections):
            end = detections[i + 1].line_index
        else:
            end = total_lines
        # Prefer the captured numbering_prefix from candidate extraction;
        # fall back to parsing the raw text. Numbered sub-sections like
        # "1.2.3" yield depth 3; plain headings stay at depth 1.
        depth = _depth_from_prefix(getattr(d, "numbering_prefix", "")) \
            if getattr(d, "numbering_prefix", "") \
            else _depth_from_heading(d.raw_text)
        sections.append(HierarchySection(
            raw_heading=d.raw_text,
            canonical_label=d.canonical_label,
            confidence=d.confidence,
            start_line=start,
            end_line=end,
            depth=depth,
        ))

    # Parent-child wiring: walk forward, maintain a stack of open ancestors.
    # When a section's depth <= top-of-stack, pop until we find a strict
    # ancestor; that ancestor's index is the parent.
    stack: list[int] = []  # indices into `sections`
    for i, sec in enumerate(sections):
        while stack and sections[stack[-1]].depth >= sec.depth:
            stack.pop()
        sec.parent_index = stack[-1] if stack else -1
        if sec.parent_index >= 0:
            sections[sec.parent_index].children_indices.append(i)
        stack.append(i)

    return sections


def section_text(text: str, section: HierarchySection) -> str:
    """Extract a section's body text from the original document text.

    Returns lines [start_line, end_line) joined with newlines. The heading
    line itself IS included so cleanup utilities can find it.
    """
    if not text:
        return ""
    lines = text.splitlines()
    start = max(0, int(section.start_line))
    end = max(start, min(len(lines), int(section.end_line)))
    return "\n".join(lines[start:end])
