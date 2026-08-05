"""Reindex Attention.pdf with the patched section/title/chunk-size logic
and replay the failing query end-to-end to confirm the fix.

Bypasses the Redis worker queue so we don't need a worker running for the
test — calls process_document_indexing(...) directly. Equivalent to what
the worker would do off the queue.

Usage:
    PYTHONPATH=. venv/python.exe scripts/reindex_and_replay_attention.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, str(Path(__file__).parent.parent.absolute()))

from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.indexing_job import IndexingJob  # noqa: E402
from app.worker.indexing import process_document_indexing  # noqa: E402

# NOTE: we deliberately do NOT import IngestService here — it imports rq
# (Redis Queue), which fails on Windows with `cannot find context for 'fork'`
# because RQ's scheduler uses get_context('fork') at module-load time.
# We talk to the IndexingJob table directly and call process_document_indexing
# inline; the queue is only there to schedule across hosts and we don't need
# that for a one-shot reindex on this box.


DOC_ID = os.getenv("DOC_ID", "19292173-19ef-4820-bdc4-165c5bb7fd83")  # Attention.pdf
TENANT = os.getenv("TENANT_ID", "d4f8a53d-41e8-45d6-8223-b9015b11940c")
QUESTION = os.getenv("QUESTION", "what is abstract of attention.pdf")


def _safe_print(s) -> str:
    return str(s).encode("ascii", errors="replace").decode("ascii", errors="replace")


def reindex_synchronously() -> str:
    """Create a reindex IndexingJob row directly, then run the indexer inline."""
    db = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == DOC_ID).first()
        if not document:
            raise RuntimeError(f"document {DOC_ID} not found")
        document.status = "queued"
        document.progress_percent = 0
        document.error_message = None

        # Mirror what IngestService.reindex_document writes, minus the
        # rq enqueue at the end. resume_from_stage='raw' tells the indexer
        # to start over from the raw upload (re-extract, re-normalize,
        # re-chunk, re-embed) — which is exactly what we want so the new
        # section/title/chunk-size logic runs.
        job = IndexingJob(
            document_id=document.id,
            tenant_id=document.user_id,
            job_type="reindex",
            priority=2,
            status="pending",
            attempts=0,
            idempotency_key=f"reindex-manual-{document.id}-{uuid.uuid4().hex[:8]}",
            resume_from_stage="raw",
        )
        db.add(job)
        db.commit()
        job_id = job.id
        print(f"reindex: created IndexingJob id={job_id} for document_id={document.id}")
    finally:
        db.close()

    print("reindex: processing inline (bypassing worker queue)...")
    process_document_indexing(document_id=DOC_ID, job_id=job_id)
    print("reindex: process_document_indexing returned")
    return job_id


def show_post_state() -> None:
    """Verify the fixes landed in the new ingestion: parent section, title, chunk size."""
    db = SessionLocal()
    try:
        ver = db.execute(text("""
            SELECT id, dense_asset_ready, sparse_asset_ready,
                   lifecycle_stage, promotion_status, validation_passed,
                   parent_count, child_count
            FROM document_versions
            WHERE document_id = :d AND soft_deleted = false
            ORDER BY version_no DESC LIMIT 1
        """), {"d": DOC_ID}).first()
        print()
        print("=== latest document_version ===")
        if ver is None:
            print("  (none)")
            return
        print(f"  id={ver.id}")
        print(f"  dense_ready={ver.dense_asset_ready}  sparse_ready={ver.sparse_asset_ready}")
        print(f"  lifecycle={ver.lifecycle_stage}  promotion={ver.promotion_status}  validation_passed={ver.validation_passed}")
        print(f"  parent_count={ver.parent_count}  child_count={ver.child_count}")

        print()
        print("=== parent section_path distribution (top 10) ===")
        rows = db.execute(text("""
            SELECT section_path, count(*) AS n
            FROM parent_nodes
            WHERE document_id = :d AND document_version_id = :v
            GROUP BY 1 ORDER BY n DESC LIMIT 10
        """), {"d": DOC_ID, "v": ver.id}).all()
        for r in rows:
            print(f"  n={r.n:3d}  section_path={_safe_print(r.section_path)!r}")

        print()
        print("=== chunk size sanity (avg/min/max body_text length) ===")
        row = db.execute(text("""
            SELECT count(*) AS n,
                   avg(LENGTH(body_text)) AS avg_len,
                   min(LENGTH(body_text)) AS min_len,
                   max(LENGTH(body_text)) AS max_len
            FROM child_nodes
            WHERE document_id = :d AND document_version_id = :v
              AND body_text IS NOT NULL
        """), {"d": DOC_ID, "v": ver.id}).first()
        if row:
            print(f"  n={row.n}  avg={float(row.avg_len or 0):.0f}  min={row.min_len}  max={row.max_len}")

        print()
        print("=== child title sanity (should be human filename) ===")
        rows = db.execute(text("""
            SELECT DISTINCT title FROM child_nodes
            WHERE document_id = :d AND document_version_id = :v
        """), {"d": DOC_ID, "v": ver.id}).all()
        for r in rows: print(f"  title={_safe_print(r.title)!r}")

        print()
        print("=== abstract chunk lookup (should find a single coherent chunk) ===")
        rows = db.execute(text("""
            SELECT global_child_index, section_path,
                   substring(body_text for 200) AS preview,
                   LENGTH(body_text) AS body_len
            FROM child_nodes
            WHERE document_id = :d AND document_version_id = :v
              AND body_text ILIKE '%dominant sequence transduction%'
            LIMIT 5
        """), {"d": DOC_ID, "v": ver.id}).all()
        for r in rows:
            print(f"  idx={r.global_child_index}  section={_safe_print(r.section_path)!r}  body_len={r.body_len}")
            print(f"    body: {_safe_print(r.preview)!r}")
    finally:
        db.close()


async def replay_query() -> None:
    """Run the failing query through the full LangGraph; show the answer."""
    from langchain_core.messages import HumanMessage, AIMessage
    from app.agent.graph.graph import graph

    print()
    print(f"=== replaying query end-to-end ===")
    print(f"  question: {QUESTION!r}")
    cfg = {
        "configurable": {
            "thread_id": str(uuid.uuid4()),
            "user_id": TENANT,
            "retriever_provider": "pgvector",
            "selected_document_ids": [DOC_ID],  # scope to attention.pdf
        }
    }
    output = await graph.ainvoke({"messages": [HumanMessage(content=QUESTION)]}, config=cfg)
    messages = output.get("messages") or []
    answer = ""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            answer = str(getattr(msg, "content", "") or "")
            break
    print()
    print("=== ANSWER ===")
    print(_safe_print(answer))


def main() -> None:
    reindex_synchronously()
    show_post_state()
    asyncio.run(replay_query())


if __name__ == "__main__":
    main()
