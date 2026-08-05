"""Debug reranker: compare multiple query phrasings + known-good sanity case."""
import os
from dotenv import load_dotenv

load_dotenv()

from sqlalchemy import text
from app.agent.retrieval import PgFtsKeywordRetriever, QueryRuntimeContext
from app.core.database import SessionLocal
from app.agent.graph.graph import get_bge_reranker

TENANT_ID = "d4f8a53d-41e8-45d6-8223-b9015b11940c"


def _load(tenant_id):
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
    reranker, device = get_bge_reranker()
    print(f"Loaded BGE reranker on device={device}")

    print("\n==== sanity test: known-good pair ====")
    sanity_pairs = [
        ("What is the capital of France?", "Paris is the capital and most populous city of France."),
        ("What is the capital of France?", "Bananas are a tropical fruit high in potassium."),
    ]
    scores = reranker.predict(sanity_pairs).tolist()
    for (q, p), s in zip(sanity_pairs, scores):
        print(f"  score={s:+.3f}  q={q!r} p={p!r}")

    doc_ids, ver_ids = _load(TENANT_ID)
    ctx = QueryRuntimeContext(
        tenant_id=TENANT_ID, user_id=TENANT_ID, is_admin=True,
        allowed_acl_tags=set(), allowed_document_ids=doc_ids,
        allowed_version_ids=ver_ids, strict_acl=False,
        retrieval_mode="hybrid", selected_document_ids=[],
    )

    queries = [
        "what is the amin education",
        "What is Amin Sharif's educational background?",
        "amin sharif education degrees",
    ]
    for q in queries:
        print(f"\n==== query: {q!r} ====")
        r = PgFtsKeywordRetriever(runtime_context=ctx, top_k=20)
        docs = r._search(q)
        pairs = [(q, d.page_content) for d in docs]
        scores = reranker.predict(pairs).tolist()
        ranked = sorted(zip(docs, scores), key=lambda x: x[1], reverse=True)
        best = ranked[0][1] if ranked else 0.0
        print(f"  best raw score = {best:+.3f}  (total docs: {len(docs)})")
        for i, (d, s) in enumerate(ranked[:5], 1):
            doc_title = (d.metadata or {}).get("document_title") or ""
            print(f"  #{i} raw={s:+.3f}  doc={doc_title[:30]!r} body={d.page_content[:80]!r}")


if __name__ == "__main__":
    main()
