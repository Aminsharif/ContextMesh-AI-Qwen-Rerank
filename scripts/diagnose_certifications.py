"""Trace the certifications query end-to-end: retrieve → rerank → pack.

Shows whether the LLM actually saw the certifications content or whether
something dropped it on the way.
"""
import os
from dotenv import load_dotenv
load_dotenv()

from sqlalchemy import text
from app.agent.retrieval import PgFtsKeywordRetriever, QueryRuntimeContext
from app.core.database import SessionLocal
from app.agent.graph.graph import get_bge_reranker, _normalize_rerank_score, MAX_RERANK_DOC_CHARS
import torch

TENANT_ID = "d4f8a53d-41e8-45d6-8223-b9015b11940c"
QUERY = "what is amin sharif Professional Courses & Certifications"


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


def _contains_certs(text_: str) -> bool:
    if not text_:
        return False
    lower = text_.lower()
    markers = ["lang chain academy", "i neuron", "udemy", "microsoft certif",
               "idb-bisew", "html5", "asp", "ambient agents"]
    return any(m in lower for m in markers)


def main():
    print(f"Query: {QUERY!r}")

    doc_ids, ver_ids = _load(TENANT_ID)
    ctx = QueryRuntimeContext(
        tenant_id=TENANT_ID, user_id=TENANT_ID, is_admin=True,
        allowed_acl_tags=set(), allowed_document_ids=doc_ids,
        allowed_version_ids=ver_ids, strict_acl=False,
        retrieval_mode="hybrid", selected_document_ids=[],
    )

    # ---- 1. What does raw DB see? Any chunk containing certifications?
    print("\n[1] Chunks in DB containing cert markers (Lang Chain Academy, i Neuron, etc)")
    db = SessionLocal()
    try:
        rows = db.execute(
            text("""
                SELECT child_id, document_id, substring(body_text, 1, 150) AS preview
                FROM child_nodes
                WHERE tenant_id = :t
                  AND (lower(body_text) LIKE '%lang chain academy%'
                       OR lower(body_text) LIKE '%i neuron%'
                       OR lower(body_text) LIKE '%idb-bisew%'
                       OR lower(body_text) LIKE '%ambient agents%')
                LIMIT 20
            """),
            {"t": TENANT_ID},
        ).mappings().all()
        for r in rows:
            print(f"  chunk={r['child_id'][:60]}  body={r['preview']!r}")
        print(f"  total: {len(rows)}")
    finally:
        db.close()

    # ---- 2. BM25 retrieval
    print("\n[2] BM25 retrieval")
    r = PgFtsKeywordRetriever(runtime_context=ctx, top_k=20)
    bm25_docs = r._search(QUERY)
    print(f"  returned {len(bm25_docs)} docs")
    for i, d in enumerate(bm25_docs[:10], 1):
        marker = " <== CONTAINS CERTS" if _contains_certs(d.page_content) else ""
        doc_title = (d.metadata or {}).get("document_title") or ""
        print(f"  #{i}  doc={doc_title[:25]!r}  body={d.page_content[:100]!r}{marker}")

    # ---- 3. Rerank
    print("\n[3] Rerank (raw logits)")
    reranker, _ = get_bge_reranker()
    pairs = [(QUERY, d.page_content) for d in bm25_docs]
    raw_scores = reranker.predict(pairs, activation_fn=torch.nn.Identity()).tolist()
    normalized = [_normalize_rerank_score(v) for v in raw_scores]
    ranked = sorted(zip(bm25_docs, raw_scores, normalized), key=lambda x: x[2], reverse=True)
    print(f"  best norm={ranked[0][2]:.3f}  floor=0.15")
    for i, (d, raw, norm) in enumerate(ranked[:8], 1):
        marker = " <== CONTAINS CERTS" if _contains_certs(d.page_content) else ""
        print(f"  #{i}  norm={norm:.3f} raw={raw:+.2f}  body={d.page_content[:80]!r}{marker}")

    # ---- 4. What does context packing send to the LLM?
    print("\n[4] Packing: which chunks would survive MAX_CONTEXT_DOC_CHARS + token budget")
    # Replicate the simple truncation the reranker's enrichment uses.
    # Real packing is in _pack_context_blocks, but the first-order
    # question is whether any top-ranked chunk contains the cert markers.
    top_chunks = [d for d, _, _ in ranked[:8]]
    any_top_has_certs = any(_contains_certs(d.page_content) for d in top_chunks)
    print(f"  any top-8 reranked chunk contains certs? {any_top_has_certs}")
    if not any_top_has_certs:
        print("  >> PROBLEM: the certifications content never makes it to top-8 reranked")
        print("  >> The LLM can't cite what it can't see. Check chunk boundaries + rerank.")


if __name__ == "__main__":
    main()
