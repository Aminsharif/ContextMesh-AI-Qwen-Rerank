"""
Benchmark PgFtsKeywordRetriever._search against representative queries.

Why: the per-query retrieval timeout is 8s; we previously saw 12s on
"large language models paper"-style queries. After simplifying the BM25
SQL (dropped documents JOIN, collapsed ts_rank_cd to a single indexable
expression, removed parent columns from rank), each query should return
well under 1s even on the full corpus.
"""
import os
import time

from dotenv import load_dotenv

load_dotenv()

from sqlalchemy import text
from app.agent.retrieval import PgFtsKeywordRetriever, QueryRuntimeContext
from app.core.database import SessionLocal


TENANT_ID = os.getenv("BENCH_TENANT_ID", "d4f8a53d-41e8-45d6-8223-b9015b11940c")


def _load_allowed_ids(tenant_id: str) -> tuple[set[str], set[str]]:
    """Return (allowed_document_ids, allowed_version_ids) for the tenant."""
    db = SessionLocal()
    try:
        doc_rows = db.execute(
            text("SELECT id::text AS id FROM documents WHERE user_id = :t"),
            {"t": tenant_id},
        ).mappings().all()
        ver_rows = db.execute(
            text(
                "SELECT dv.id::text AS id FROM document_versions dv "
                "JOIN documents d ON d.id = dv.document_id "
                "WHERE d.user_id = :t"
            ),
            {"t": tenant_id},
        ).mappings().all()
        return (
            {str(r["id"]) for r in doc_rows},
            {str(r["id"]) for r in ver_rows},
        )
    finally:
        db.close()

QUERIES = [
    "what is amin sharif phone number",
    "What is Amin Sharif's mother tongue",
    "what is the conclusion of the large language models paper",
    "how do transformers handle long context",
    "summarize the survey on retrieval augmented generation",
]


def bench() -> None:
    allowed_doc_ids, allowed_ver_ids = _load_allowed_ids(TENANT_ID)
    print(f"tenant has {len(allowed_doc_ids)} docs / {len(allowed_ver_ids)} versions")
    ctx = QueryRuntimeContext(
        tenant_id=TENANT_ID,
        user_id=TENANT_ID,
        is_admin=True,
        allowed_acl_tags=set(),
        allowed_document_ids=allowed_doc_ids,
        allowed_version_ids=allowed_ver_ids,
        strict_acl=False,
        retrieval_mode="hybrid",
        selected_document_ids=[],
    )
    retriever = PgFtsKeywordRetriever(runtime_context=ctx, top_k=20)

    # warm the connection pool / JIT
    retriever._search(QUERIES[0])

    print(f"{'ms':>8}  {'hits':>5}  query")
    print("-" * 80)
    for q in QUERIES:
        t0 = time.perf_counter()
        docs = retriever._search(q)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        print(f"{elapsed_ms:8.0f}  {len(docs):5d}  {q!r}")


if __name__ == "__main__":
    bench()
