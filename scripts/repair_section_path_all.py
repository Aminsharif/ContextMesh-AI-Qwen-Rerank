"""Run scripts/repair_section_path.py against EVERY active document.

Iterates over all documents that have an active+promoted version and
applies the same surgical fix: rerun section detection on parent text,
update section_path everywhere, run cleanup on summary_text. Skips docs
already in good shape (where 0 updates would be applied).

Why this exists: each document was ingested with the old hardcoded-
whitelist section detector and had its parents tagged with whatever
heading the heuristic happened to pick first. The new pipeline does
better, but content_fingerprint dedup blocks reindex from re-running
the new code on existing docs. The repair script bypasses that by
operating directly on parent_nodes + cmetadata.

Usage:
    PYTHONPATH=. venv/python.exe scripts/repair_section_path_all.py
        [--dry-run]   # list what WOULD be repaired without changing anything
        [--limit N]   # cap number of docs (useful for testing)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, str(Path(__file__).parent.parent.absolute()))

from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402


REPAIR_SCRIPT = Path(__file__).parent / "repair_section_path.py"


def _list_active_documents(limit: int | None = None, include_loadtest: bool = False) -> list[tuple[str, str]]:
    """Return [(document_id, file_name), ...] for docs with an
    active+promoted version. Synthetic loadtest.bin docs (random vectors,
    random text) are excluded by default — repairing them wastes compute
    because the classifier can't usefully label random word salads."""
    db = SessionLocal()
    try:
        rows = db.execute(text("""
            SELECT d.id::text AS doc_id, d.file_name
            FROM documents d
            JOIN document_versions dv ON dv.document_id = d.id
            WHERE dv.is_active = true
              AND dv.lifecycle_stage = 'promoted'
              AND dv.soft_deleted = false
            GROUP BY d.id, d.file_name
            ORDER BY d.created_at DESC
        """)).all()
        if not include_loadtest:
            rows = [r for r in rows if r.file_name != "loadtest.bin"]
        if limit:
            rows = rows[:limit]
        return [(r.doc_id, r.file_name) for r in rows]
    finally:
        db.close()


def _safe(s: str) -> str:
    return str(s or "").encode("ascii", errors="replace").decode("ascii", errors="replace")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="list docs without repairing")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--include-loadtest", action="store_true",
                        help="also repair synthetic loadtest.bin docs (off by default)")
    args = parser.parse_args()

    docs = _list_active_documents(limit=args.limit, include_loadtest=args.include_loadtest)
    print(f"found {len(docs)} active+promoted documents")
    print()
    for i, (doc_id, name) in enumerate(docs, start=1):
        print(f"[{i}/{len(docs)}]  {doc_id}  {_safe(name)}")
        if args.dry_run:
            continue
        # Spawn the per-doc repair script. Inheriting env passes through
        # PYTHONPATH/DB settings/etc.
        env = dict(os.environ)
        env["DOC_ID"] = doc_id
        env.setdefault("PYTHONPATH", str(Path(__file__).parent.parent.absolute()))
        result = subprocess.run(
            [sys.executable, "-u", str(REPAIR_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
        )
        # Filter the per-script output down to the headline lines.
        for line in result.stdout.splitlines():
            if any(tok in line for tok in ("repair:", "applied", "cleaned", "uncertain")):
                print(f"    {line}")
        if result.returncode != 0:
            print(f"    ERROR rc={result.returncode}")
            for line in (result.stderr or "").splitlines()[-5:]:
                print(f"    !! {line}")
        print()


if __name__ == "__main__":
    main()
