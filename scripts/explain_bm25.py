"""EXPLAIN ANALYZE for the worst BM25 query, built the same way the retriever builds it."""
import os, time
from dotenv import load_dotenv
from sqlalchemy import text

load_dotenv()

from app.agent.retrieval import PgFtsKeywordRetriever, QueryRuntimeContext
from app.core.database import SessionLocal

TENANT_ID = "d4f8a53d-41e8-45d6-8223-b9015b11940c"
QUERY = "what is the conclusion of the large language models paper"


def _load_allowed_ids(tenant_id):
    db = SessionLocal()
    try:
        docs = {str(r["id"]) for r in db.execute(
            text("SELECT id::text AS id FROM documents WHERE user_id = :t"),
            {"t": tenant_id}).mappings().all()}
        vers = {str(r["id"]) for r in db.execute(
            text("SELECT dv.id::text AS id FROM document_versions dv JOIN documents d ON d.id = dv.document_id WHERE d.user_id = :t"),
            {"t": tenant_id}).mappings().all()}
        return docs, vers
    finally:
        db.close()


def main():
    doc_ids, ver_ids = _load_allowed_ids(TENANT_ID)
    ctx = QueryRuntimeContext(
        tenant_id=TENANT_ID, user_id=TENANT_ID, is_admin=True,
        allowed_acl_tags=set(), allowed_document_ids=doc_ids,
        allowed_version_ids=ver_ids, strict_acl=False,
        retrieval_mode="hybrid", selected_document_ids=[],
    )
    r = PgFtsKeywordRetriever(runtime_context=ctx, top_k=20)

    # Monkey-patch _search to instead return the SQL + params by intercepting
    # the db.execute call. Easier: copy the SQL-building part.
    import app.agent.retrieval as mod
    original_session = mod.SessionLocal

    captured = {}
    class _CaptureSession:
        def __init__(self): self._real = original_session()
        def execute(self, sql, params=None):
            captured["sql"] = str(sql)
            captured["params"] = params or {}
            # Return a dummy empty result
            class _E:
                def mappings(self_inner): return self_inner
                def all(self_inner): return []
            return _E()
        def close(self): self._real.close()
    mod.SessionLocal = _CaptureSession
    try:
        r._search(QUERY)
    finally:
        mod.SessionLocal = original_session

    sql = captured["sql"]
    params = captured["params"]
    # Run EXPLAIN ANALYZE
    db = SessionLocal()
    try:
        explain_sql = text("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + sql)
        t0 = time.perf_counter()
        rows = db.execute(explain_sql, params).all()
        elapsed = (time.perf_counter() - t0) * 1000
        print(f"EXPLAIN round-trip: {elapsed:.0f}ms")
        for row in rows:
            print(row[0])
    finally:
        db.close()


if __name__ == "__main__":
    main()
