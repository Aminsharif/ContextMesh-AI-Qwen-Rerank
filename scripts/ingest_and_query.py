"""End-to-end test: ingest a local file and run a query against it.

Mirrors the production ingest path (file copy -> Document row -> IndexingJob
-> process_document_indexing) but bypasses the rq queue (Windows can't
import the rq scheduler — see scripts/reindex_and_replay_attention.py for
that history).

After ingestion, promotes the resulting version, then runs the LangGraph
end-to-end with the user's question and prints the answer.

Usage:
    PYTHONPATH=. venv/python.exe scripts/ingest_and_query.py \\
        --file "C:/Users/amins/OneDrive/Desktop/Amin Sharif.pdf" \\
        --tenant-id <uuid> \\
        --question "what is amin sharif education"
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, str(Path(__file__).parent.parent.absolute()))

from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.indexing_job import IndexingJob  # noqa: E402
from app.worker.indexing import process_document_indexing  # noqa: E402


ALLOWED = {".pdf", ".txt", ".md", ".docx", ".csv", ".xlsx", ".html", ".htm"}


def _safe(s) -> str:
    return str(s or "").encode("ascii", errors="replace").decode("ascii", errors="replace")


def _stage_file(source_path: Path, user_id: str, settings) -> tuple[str, int, str, str]:
    """Copy source file into the project's storage tree.

    Returns (stored_filename, total_bytes, file_checksum, relative_storage_path).
    """
    if not source_path.exists() or not source_path.is_file():
        raise SystemExit(f"file not found: {source_path}")
    file_ext = source_path.suffix.lower()
    if file_ext not in ALLOWED:
        raise SystemExit(f"unsupported file type: {file_ext}")

    storage_root = Path(settings.FILE_UPLOAD_DIR or "storage")
    user_dir = storage_root / "files" / "users" / user_id / "documents" / "raw"
    user_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{file_ext}"
    destination = user_dir / stored_name
    relative_path = Path("files") / "users" / user_id / "documents" / "raw" / stored_name

    sha = hashlib.sha256()
    total = 0
    with source_path.open("rb") as src, destination.open("wb") as dst:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            sha.update(chunk)
            dst.write(chunk)
    return stored_name, total, sha.hexdigest(), str(relative_path).replace("\\", "/")


def ingest_inline(file_path: str, tenant_id: str, original_name: str | None = None) -> str:
    """Stage the file, create Document + IndexingJob rows, and run
    process_document_indexing inline. Returns the document_id."""
    s = get_settings()
    src = Path(file_path)
    file_ext = src.suffix.lower()
    file_name = original_name or src.name

    print(f"ingest: source={file_path}")
    stored_name, size, checksum, rel_path = _stage_file(src, tenant_id, s)
    print(f"ingest: copied -> {rel_path}  size={size}  sha256={checksum[:16]}...")

    db = SessionLocal()
    try:
        doc = Document(
            user_id=tenant_id,
            file_name=file_name,
            file_type=file_ext.lstrip("."),
            file_size=size,
            source_url=rel_path,
            status="queued",
            progress_percent=0,
        )
        db.add(doc)
        db.flush()
        doc_id = doc.id

        job = IndexingJob(
            document_id=doc_id,
            tenant_id=tenant_id,
            job_type="realtime_index",
            priority=1,
            status="pending",
            attempts=0,
            idempotency_key=f"manual-{checksum[:16]}-{uuid.uuid4().hex[:8]}",
            source_checksum_sha256=checksum,
            resume_from_stage="raw",
        )
        db.add(job)
        db.commit()
        job_id = job.id
        print(f"ingest: document_id={doc_id}  job_id={job_id}")
    finally:
        db.close()

    print("ingest: running process_document_indexing inline (bypassing rq queue)...")
    process_document_indexing(document_id=doc_id, job_id=job_id)
    print("ingest: process_document_indexing returned")
    return doc_id


def promote_latest_version(document_id: str) -> str | None:
    """If the latest validated version isn't promoted, promote it.
    Returns the version_id we promoted, or None."""
    db = SessionLocal()
    try:
        active = db.execute(text("""
            SELECT id, version_no, lifecycle_stage, promotion_status
            FROM document_versions
            WHERE document_id = :d AND soft_deleted = false
            ORDER BY version_no DESC LIMIT 1
        """), {"d": document_id}).first()
        if active is None:
            print("promote: no document_version found")
            return None
        print(f"promote: latest version v{active.version_no}  lifecycle={active.lifecycle_stage}  promotion={active.promotion_status}")
        if active.lifecycle_stage == "promoted" and active.promotion_status == "promoted":
            print("promote: already promoted; nothing to do")
            return active.id
        now = datetime.utcnow()
        db.execute(text("""
            UPDATE document_versions
            SET is_active = true,
                lifecycle_stage = 'promoted',
                promotion_status = 'promoted',
                promoted_at = :now
            WHERE id = :v
        """), {"v": active.id, "now": now})
        db.execute(text("""
            UPDATE documents SET latest_version_id = :v WHERE id = :d
        """), {"v": active.id, "d": document_id})
        db.commit()
        print(f"promote: marked v{active.version_no} as active+promoted")
        return active.id
    finally:
        db.close()


def show_post_state(document_id: str, version_id: str | None) -> None:
    db = SessionLocal()
    try:
        v = version_id or db.execute(text("""
            SELECT id FROM document_versions WHERE document_id=:d
            AND lifecycle_stage='promoted' AND soft_deleted=false
            ORDER BY version_no DESC LIMIT 1
        """), {"d": document_id}).scalar()
        if not v:
            print("post: no promoted version")
            return

        print()
        print("=== parent section_path distribution ===")
        rows = db.execute(text("""
            SELECT section_path, count(*) AS n
            FROM parent_nodes WHERE document_version_id = :v
            GROUP BY 1 ORDER BY n DESC LIMIT 12
        """), {"v": v}).all()
        for r in rows:
            print(f"  n={r.n:2d}  section_path={_safe(r.section_path)!r}")

        print()
        print("=== child chunk size sanity ===")
        r = db.execute(text("""
            SELECT count(*) AS n,
                   avg(LENGTH(body_text))::int AS avg_len,
                   min(LENGTH(body_text)) AS min_len,
                   max(LENGTH(body_text)) AS max_len
            FROM child_nodes WHERE document_version_id = :v AND body_text IS NOT NULL
        """), {"v": v}).first()
        if r:
            print(f"  n={r.n}  avg={r.avg_len}  min={r.min_len}  max={r.max_len}")

        print()
        print("=== child title sanity (should be human filename) ===")
        for r in db.execute(text("""
            SELECT DISTINCT title FROM child_nodes WHERE document_version_id = :v
        """), {"v": v}).all():
            print(f"  title={_safe(r.title)!r}")
    finally:
        db.close()


async def replay_query(question: str, tenant_id: str, document_id: str) -> str:
    from langchain_core.messages import HumanMessage, AIMessage
    from app.agent.graph.graph import graph
    cfg = {"configurable": {
        "thread_id": str(uuid.uuid4()),
        "user_id": tenant_id,
        "retriever_provider": "pgvector",
        "selected_document_ids": [document_id],
    }}
    output = await graph.ainvoke(
        {"messages": [HumanMessage(content=question)]},
        config=cfg,
    )
    answer = ""
    for msg in reversed(output.get("messages") or []):
        if isinstance(msg, AIMessage):
            answer = str(getattr(msg, "content", "") or "")
            break
    return answer


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", required=True, help="path to file to ingest")
    parser.add_argument("--tenant-id", required=True, help="user_id / tenant_id to ingest under")
    parser.add_argument("--question", required=True)
    parser.add_argument("--keep-original-name", action="store_true",
                        help="preserve the source file's original name in Document.file_name (default true)")
    args = parser.parse_args()

    src = Path(args.file)
    doc_id = ingest_inline(args.file, args.tenant_id, original_name=src.name)
    promote_latest_version(doc_id)
    show_post_state(doc_id, version_id=None)

    print()
    print("=" * 70)
    print(f"QUESTION: {args.question!r}")
    print("=" * 70)
    answer = asyncio.run(replay_query(args.question, args.tenant_id, doc_id))
    print("ANSWER:")
    print(_safe(answer))
    print("=" * 70)


if __name__ == "__main__":
    main()
