"""Surgically repair `section_path` on parent_nodes and child_nodes for a
specific document, using the new heuristic+embedding section pipeline.

Why this exists: a previous ingest run baked in wrong section labels
(e.g. "Google Brain" for the Abstract parent). A full reindex is blocked
because the indexer dedupes on content_fingerprint and skips work when
the source file hasn't changed — even if the ingest CODE has changed.
This script bypasses that by running ONLY the section-detection step
against existing parent_nodes.summary_text and propagating the result
down to children + cmetadata.

Does NOT re-embed, re-chunk, or touch the vector store payload (just the
JSON metadata fields that retrieval.py reads).

Usage:
    PYTHONPATH=. venv/python.exe scripts/repair_section_path.py
        [--document-id <uuid>] [--version-no 2]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, str(Path(__file__).parent.parent.absolute()))

from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.ingest.section_detection import (  # noqa: E402
    clean_section_content,
    detect_primary_section,
    last_classification_label,
    was_last_classification_confident,
)


DEFAULT_DOC_ID = os.getenv("DOC_ID", "19292173-19ef-4820-bdc4-165c5bb7fd83")  # Attention.pdf


def _safe(s) -> str:
    return str(s or "").encode("ascii", errors="replace").decode("ascii", errors="replace")


def repair(document_id: str, version_no: int | None) -> None:
    db = SessionLocal()
    try:
        # Resolve target version
        if version_no is not None:
            version_id = db.execute(text(
                "SELECT id FROM document_versions WHERE document_id = :d AND version_no = :v"
            ), {"d": document_id, "v": version_no}).scalar()
        else:
            version_id = db.execute(text("""
                SELECT id FROM document_versions
                WHERE document_id = :d AND is_active = true AND soft_deleted = false
                ORDER BY version_no DESC LIMIT 1
            """), {"d": document_id}).scalar()
        if not version_id:
            raise SystemExit(f"no document_version found for document_id={document_id}")
        print(f"repair: document_version_id={version_id}")

        # Walk parents, run pipeline, collect updates
        rows = db.execute(text("""
            SELECT parent_id, section_path, summary_text
            FROM parent_nodes
            WHERE document_version_id = :v
            ORDER BY parent_index
        """), {"v": version_id}).all()
        print(f"repair: scanning {len(rows)} parent rows")

        per_parent_new_section: dict[str, str] = {}
        kept = updated = uncertain = 0
        for r in rows:
            old_section = (r.section_path or "").strip()
            new_section = detect_primary_section(r.summary_text or "")
            confident = was_last_classification_confident()
            # Only overwrite when classifier is confident — otherwise keep
            # whatever was there. Avoids degrading good labels with weak guesses.
            if not confident:
                uncertain += 1
                # If the old label is also clearly bogus (one of the known
                # noise labels we've seen), use the heuristic guess anyway.
                # This recovers the worst cases without hurting good ones.
                if old_section in {"main", "<EOS>"} or "Layer" in old_section or "EN-" in old_section:
                    if new_section:
                        per_parent_new_section[r.parent_id] = new_section
                continue
            if old_section == new_section:
                kept += 1
                continue
            updated += 1
            per_parent_new_section[r.parent_id] = new_section

        print(f"repair: parents kept={kept} updated={updated} uncertain={uncertain}")

        if not per_parent_new_section:
            print("repair: nothing to update")
            return

        # Apply parent updates
        for pid, new_sec in per_parent_new_section.items():
            db.execute(text("""
                UPDATE parent_nodes
                SET section_path = :sec,
                    metadata_json = jsonb_set(
                        jsonb_set(metadata_json::jsonb, '{section}', to_jsonb(CAST(:sec AS text)), true),
                        '{section_path}', to_jsonb(CAST(:sec AS text)), true
                    )::json
                WHERE parent_id = :pid AND document_version_id = :v
            """), {"sec": new_sec, "pid": pid, "v": version_id})

        # Propagate to children of those parents
        for pid, new_sec in per_parent_new_section.items():
            db.execute(text("""
                UPDATE child_nodes
                SET section_path = :sec,
                    metadata_json = jsonb_set(
                        jsonb_set(metadata_json::jsonb, '{section}', to_jsonb(CAST(:sec AS text)), true),
                        '{section_path}', to_jsonb(CAST(:sec AS text)), true
                    )::json
                WHERE parent_id = :pid AND document_version_id = :v
            """), {"sec": new_sec, "pid": pid, "v": version_id})

        # Propagate to langchain_pg_embedding cmetadata so dense retrieval's
        # JSONB filter sees the corrected section. Match by document_version_id
        # in cmetadata + parent_id.
        for pid, new_sec in per_parent_new_section.items():
            db.execute(text("""
                UPDATE langchain_pg_embedding
                SET cmetadata = jsonb_set(
                    jsonb_set(cmetadata, '{section}', to_jsonb(CAST(:sec AS text)), true),
                    '{section_path}', to_jsonb(CAST(:sec AS text)), true
                )
                WHERE cmetadata->>'parent_id' = :pid
                  AND cmetadata->>'document_version_id' = :v
            """), {"sec": new_sec, "pid": pid, "v": version_id})

        db.commit()
        print(f"repair: applied {len(per_parent_new_section)} parent updates + propagation")

        # Phase 2 of the repair: trim each parent's summary_text down to
        # just the section body (drop pre-heading author/email lines and
        # trailing footnote/conference/arXiv noise). This is what actually
        # makes the LLM stop quoting the NIPS footer instead of the abstract.
        # Only runs for parents whose section_path is a canonical academic
        # label — the cleanup function passes through anything else.
        print()
        print("repair: phase 2 — cleaning parent summary_text")
        cleaned_count = 0
        rows = db.execute(text("""
            SELECT parent_id, section_path, summary_text
            FROM parent_nodes
            WHERE document_version_id = :v
        """), {"v": version_id}).all()
        for r in rows:
            old_text = r.summary_text or ""
            if not old_text:
                continue
            # Re-run the classifier on this parent's text so we have a
            # canonical label. The pipeline's side-channel records it.
            detect_primary_section(old_text)
            label = last_classification_label()
            if not label:
                continue
            new_text = clean_section_content(
                old_text,
                raw_heading=(r.section_path or ""),
                canonical_label=label,
            )
            if not new_text or new_text == old_text:
                continue
            db.execute(text("""
                UPDATE parent_nodes
                SET summary_text = :st
                WHERE parent_id = :pid AND document_version_id = :v
            """), {"st": new_text, "pid": r.parent_id, "v": version_id})
            cleaned_count += 1
        db.commit()
        print(f"repair: cleaned summary_text on {cleaned_count} parents")

        # Show post-state summary
        print()
        print("=== new parent section_path distribution ===")
        rows = db.execute(text("""
            SELECT section_path, count(*) AS n
            FROM parent_nodes WHERE document_version_id = :v
            GROUP BY 1 ORDER BY n DESC LIMIT 15
        """), {"v": version_id}).all()
        for r in rows:
            print(f"  n={r.n:2d}  section_path={_safe(r.section_path)!r}")
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--document-id", default=DEFAULT_DOC_ID)
    parser.add_argument("--version-no", type=int, default=None,
                        help="If omitted, repairs the active version.")
    args = parser.parse_args()
    repair(args.document_id, args.version_no)


if __name__ == "__main__":
    main()
