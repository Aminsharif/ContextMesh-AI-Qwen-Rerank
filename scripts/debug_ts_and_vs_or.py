"""Simulate the full _search SQL as rewritten, for the failing query."""
import os
import re
import time
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()
engine = create_engine(os.getenv("DATABASE_URL"))

tid = "d4f8a53d-41e8-45d6-8223-b9015b11940c"
query = "what is amin sharif language & interest"
safe_query_text = re.sub(r"\s*[&|!]\s*", " ", query).strip()

_STOPWORDS = {
    "the","and","for","with","that","this","from","what","who","how","why",
    "when","where","which","are","was","were","has","have","had","but","not",
    "you","your","our","can","will","would","should","could","any","all","some",
    "into","about","over","under","than","then","also","just","only","very",
}

tokens = re.findall(r"[a-z0-9_]+", query.lower())
or_tokens = [t for t in tokens if (len(t) >= 3 and t not in _STOPWORDS)]
or_query_text = " | ".join(or_tokens[:16])
print(f"or_query_text: {or_query_text!r}")

with engine.connect() as conn:
    # Fetch allowed_version_ids for this tenant
    vids = [str(r[0]) for r in conn.execute(
        text("""
            SELECT dv.id FROM document_versions dv
            WHERE dv.tenant_id = :tid AND dv.validation_passed = true
              AND dv.soft_deleted = false AND dv.legal_hold = false
        """), {"tid": tid}).all()]
    print(f"allowed_version_ids: {len(vids)}")

    vid_placeholders = ", ".join(f":vid_{i}" for i in range(len(vids)))
    params = {
        "tid": tid, "query_text": safe_query_text, "or_query_text": or_query_text,
    }
    for i, v in enumerate(vids):
        params[f"vid_{i}"] = v

    score_terms = []
    for i, tok in enumerate(tokens[:8]):
        if len(tok) < 2:
            continue
        key = f"exact_term_{i}"
        params[key] = tok
        score_terms.append(
            f"(CASE WHEN to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, '')) @@ plainto_tsquery('simple', :{key}) THEN 0.8 ELSE 0 END)"
        )
    score_expr = " + ".join(score_terms) if score_terms else "0"

    sql = text(f"""
        SELECT c.keyword_text AS document,
               (ts_rank_cd(
                    setweight(to_tsvector('simple', COALESCE(c.keyword_text, '')), 'A')
                    || setweight(to_tsvector('simple', COALESCE(c.title, '')), 'B')
                    || setweight(to_tsvector('simple', COALESCE(p.summary_text, '')), 'C')
                    || setweight(to_tsvector('simple', COALESCE(p.section_path, '')), 'A'),
                    to_tsquery('simple', :or_query_text)
                ) + ({score_expr})) AS lexical_score
        FROM child_nodes AS c
        JOIN document_versions AS dv ON dv.id = c.document_version_id
        LEFT JOIN parent_nodes AS p
          ON p.parent_id = c.parent_id AND p.document_version_id = c.document_version_id
        WHERE c.tenant_id = :tid
          AND c.document_version_id IN ({vid_placeholders})
          AND dv.validation_passed = true
          AND dv.soft_deleted = false
          AND dv.legal_hold = false
          AND to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, ''))
              @@ to_tsquery('simple', :or_query_text)
        ORDER BY lexical_score DESC
        LIMIT 20
    """)
    start = time.perf_counter()
    rows = conn.execute(sql, params).mappings().all()
    elapsed = time.perf_counter() - start
    print(f"\nRows: {len(rows)}  elapsed: {elapsed:.2f}s")
    for r in rows[:10]:
        snippet = str(r["document"])[:120]
        print(f"  score={r['lexical_score']:.3f}  {snippet!r}")
