"""Trace why a specific chunk is (or is not) retrievable end-to-end.

Usage:
    python scripts/diagnose_chunk_retrieval.py

Edit CHUNK_PROBE and QUERY below, then run. Prints a report covering:
    1. Does the chunk exist in child_nodes?
    2. Which document_version owns it, and does that version pass retrieval filters?
    3. Does the parent_node row exist and join cleanly?
    4. Is the chunk in the pgvector embedding table (langchain_pg_embedding)?
    5. Does BM25 (as the retriever runs it) return this chunk for QUERY?
    6. Does the chunk match the ACL/lifecycle filters?
"""

import json
import os
import re
from collections import OrderedDict

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

# Substring that uniquely identifies the target chunk. Keep short + specific.
CHUNK_PROBE = "Mother Tongue: Bengali"
QUERY = "What is Amin Sharif's mother tongue"
TENANT_ID = "d4f8a53d-41e8-45d6-8223-b9015b11940c"


def _p(label, value):
    print(f"  {label:28s} : {value}")


def main() -> None:
    if not DATABASE_URL:
        print("DATABASE_URL not set"); return
    engine = create_engine(DATABASE_URL)
    with engine.connect() as conn:
        print("=" * 78)
        print(f"Probe:  {CHUNK_PROBE!r}")
        print(f"Query:  {QUERY!r}")
        print(f"Tenant: {TENANT_ID}")
        print("=" * 78)

        # ---- Step 1: does the chunk exist at all? ----
        print("\n[1] child_nodes rows whose keyword_text contains the probe")
        rows = conn.execute(text("""
            SELECT c.id, c.document_version_id, c.parent_id, c.tenant_id,
                   LEFT(c.keyword_text, 200) AS preview,
                   c.title, c.metadata_json
            FROM child_nodes c
            WHERE c.keyword_text ILIKE :pat
            ORDER BY c.id
            LIMIT 10
        """), {"pat": f"%{CHUNK_PROBE}%"}).mappings().all()
        if not rows:
            print("  !! chunk NOT found in child_nodes — ingestion/indexing failure")
            print("     Check: was user_profile_amin.txt uploaded? Did indexing complete?")
            return
        for r in rows:
            print(f"  [ok] child_node id={r['id']} tenant={r['tenant_id']}")
            _p("document_version_id", r['document_version_id'])
            _p("parent_id",          r['parent_id'])
            _p("title",              r['title'])
            _p("preview",            (r['preview'] or "")[:120])
            meta = r['metadata_json'] if isinstance(r['metadata_json'], dict) else json.loads(r['metadata_json'] or "{}")
            # Show only keys that matter for retrieval / reranker enrichment
            keys_to_show = [
                "source", "file_name", "filename", "title", "section", "section_path",
                "hierarchy_section_path", "document_title", "document_name",
                "original_filename", "acl_tags", "hierarchy_document_id",
            ]
            _p("metadata (trimmed)", {k: meta.get(k) for k in keys_to_show if k in meta})

        target = rows[0]
        target_id = target['id']
        target_dv_id = target['document_version_id']
        target_parent_id = target['parent_id']

        # ---- Step 2: document_version flags ----
        print("\n[2] document_versions row for this chunk")
        dv_cols = conn.execute(text("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name = 'document_versions'
        """)).scalars().all()
        wanted = ["id", "tenant_id", "lifecycle_stage", "promotion_status", "is_active",
                  "validation_passed", "soft_deleted", "legal_hold", "schema_compatibility",
                  "dense_asset_ready", "sparse_asset_ready", "acl_tags",
                  "document_id", "document_name", "document_title", "original_filename",
                  "file_name", "source_path", "title"]
        select_cols = [c for c in wanted if c in dv_cols]
        dv = conn.execute(text(
            f"SELECT {', '.join(select_cols)} FROM document_versions WHERE id = :id"
        ), {"id": target_dv_id}).mappings().first()
        if not dv:
            print("  !! document_version row missing — orphan chunk")
            return
        for k, v in dv.items(): _p(k, v)
        fail = []
        if dv['tenant_id'] != TENANT_ID: fail.append(f"tenant mismatch ({dv['tenant_id']} vs {TENANT_ID})")
        if not dv['validation_passed']:  fail.append("validation_passed=False")
        if dv['soft_deleted']:           fail.append("soft_deleted=True")
        if dv['legal_hold']:             fail.append("legal_hold=True")
        if dv['schema_compatibility'] == 'requires_migration': fail.append("requires_migration")
        if not dv['is_active']:          fail.append("is_active=False (promoted-only retrieval would skip this)")
        if dv['lifecycle_stage'] != 'promoted': fail.append(f"lifecycle_stage={dv['lifecycle_stage']} (promoted-only would skip)")
        if fail:
            print("  !! Filters that would EXCLUDE this chunk:")
            for f in fail: print(f"     - {f}")
        else:
            print("  [ok] All document_version filters pass")

        # ---- Step 2b: walk up to the documents row (human-readable name lives here) ----
        print("\n[2b] documents table — looking for original filename")
        doc_tables = conn.execute(text("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema='public' AND table_name IN ('documents','document','document_metadata','indexing_jobs','files')
            ORDER BY table_name
        """)).scalars().all()
        print(f"  candidate tables present: {doc_tables}")
        doc_id_candidate = None
        meta_probe = rows[0]['metadata_json'] if isinstance(rows[0]['metadata_json'], dict) else json.loads(rows[0]['metadata_json'] or "{}")
        doc_id_candidate = (
            meta_probe.get("document_id")
            or meta_probe.get("hierarchy_document_id")
        )
        _p("child.metadata document_id", doc_id_candidate)
        # Derive from document_versions if the columns are there
        if dv and 'document_id' in dv.keys():
            _p("document_versions.document_id", dv.get('document_id'))
        if dv and 'document_name' in dv.keys():
            _p("document_versions.document_name", dv.get('document_name'))
        for t in doc_tables:
            if t in {"documents", "document"}:
                cols = conn.execute(text(
                    "SELECT column_name FROM information_schema.columns WHERE table_name=:t"
                ), {"t": t}).scalars().all()
                name_cols = [c for c in cols if any(k in c for k in ("name", "title", "filename", "original"))]
                if not name_cols or not doc_id_candidate:
                    continue
                sel = ", ".join(name_cols + [c for c in cols if c in {"id", "tenant_id"}])
                doc_row = conn.execute(text(
                    f"SELECT {sel} FROM {t} WHERE id = :id"
                ), {"id": doc_id_candidate}).mappings().first()
                if doc_row:
                    print(f"  {t} row for document_id={doc_id_candidate}:")
                    for k, v in doc_row.items(): _p(f"  {k}", v)

        # ---- Step 3: parent_node join ----
        print("\n[3] parent_nodes row (for FTS join)")
        pn = conn.execute(text("""
            SELECT parent_id, document_version_id, title, section_path,
                   LEFT(summary_text, 160) AS summary_preview
            FROM parent_nodes
            WHERE parent_id = :pid AND document_version_id = :dv
        """), {"pid": target_parent_id, "dv": target_dv_id}).mappings().first()
        if not pn:
            print("  !! parent_node missing — join in retrieval SQL would drop summary/section_path columns")
        else:
            for k, v in pn.items(): _p(k, v)

        # ---- Step 4: pgvector embedding ----
        print("\n[4] langchain_pg_embedding (dense index) rows referencing this chunk")
        emb_rows = conn.execute(text("""
            SELECT uuid, collection_id, LEFT(document, 160) AS preview,
                   cmetadata
            FROM langchain_pg_embedding
            WHERE document ILIKE :pat
            LIMIT 5
        """), {"pat": f"%{CHUNK_PROBE}%"}).mappings().all()
        if not emb_rows:
            print("  !! NOT in pgvector table — dense retrieval cannot return it")
            print("     Cause candidates: embedding step skipped, or chunk was inserted only into child_nodes")
        else:
            for er in emb_rows:
                _p("uuid",       er['uuid'])
                _p("collection", er['collection_id'])
                _p("preview",    (er['preview'] or "")[:120])
                meta = er['cmetadata'] if isinstance(er['cmetadata'], dict) else json.loads(er['cmetadata'] or "{}")
                _p("meta tenant_id", meta.get('tenant_id') or meta.get('user_id'))

        # ---- Step 5: BM25 — does the retriever's query return this chunk? ----
        print("\n[5] BM25 retrieval simulation (OR tsquery used by PgFtsKeywordRetriever)")
        tokens = re.findall(r"\w+", QUERY.lower())
        stopwords = {"the", "and", "for", "with", "that", "this", "from", "what", "who",
                     "how", "why", "when", "where", "which", "are", "was", "were", "has",
                     "have", "had", "but", "not", "you", "your", "our", "can", "will",
                     "would", "should", "could", "any", "all", "some", "into", "about",
                     "over", "under", "than", "then", "also", "just", "only", "very", "is", "a", "an"}
        or_tokens = [t for t in tokens if len(t) >= 3 and t not in stopwords]
        or_query = " | ".join(OrderedDict.fromkeys(or_tokens))
        print(f"  or_query_text = {or_query!r}")

        bm25 = conn.execute(text("""
            WITH scored AS (
              SELECT c.id, c.document_version_id AS dv_id,
                     d.file_name AS doc_title,
                     LEFT(c.keyword_text, 140) AS preview,
                     (ts_rank_cd(
                         setweight(to_tsvector('simple', COALESCE(c.keyword_text, '')), 'A')
                         || setweight(to_tsvector('simple', COALESCE(c.title, '')), 'B')
                         || setweight(to_tsvector('simple', regexp_replace(COALESCE(d.file_name, ''), '[^[:alnum:]]+', ' ', 'g')), 'A'),
                         to_tsquery('simple', :or_q)
                     ) + 2.0 * ts_rank_cd(
                         setweight(to_tsvector('english', COALESCE(c.keyword_text, '')), 'A')
                         || setweight(to_tsvector('english', COALESCE(c.title, '')), 'B')
                         || setweight(to_tsvector('english', COALESCE(p.summary_text, '')), 'C')
                         || setweight(to_tsvector('english', COALESCE(p.section_path, '')), 'A')
                         || setweight(to_tsvector('english', regexp_replace(COALESCE(d.file_name, ''), '[^[:alnum:]]+', ' ', 'g')), 'A'),
                         websearch_to_tsquery('english', :raw_q)
                     )) AS score
              FROM child_nodes c
              JOIN document_versions dv ON dv.id = c.document_version_id
              LEFT JOIN parent_nodes p ON p.parent_id = c.parent_id AND p.document_version_id = c.document_version_id
              LEFT JOIN documents d ON d.id = dv.document_id
              WHERE c.tenant_id = :tenant
                AND dv.validation_passed = true
                AND dv.soft_deleted = false
                AND dv.legal_hold = false
                AND dv.schema_compatibility != 'requires_migration'
                AND (
                      to_tsvector('simple',
                          COALESCE(c.keyword_text, '') || ' '
                       || COALESCE(c.title, '') || ' '
                       || regexp_replace(COALESCE(d.file_name, ''), '[^[:alnum:]]+', ' ', 'g'))
                      @@ to_tsquery('simple', :or_q)
                   OR to_tsvector('english',
                          COALESCE(c.keyword_text, '') || ' '
                       || COALESCE(c.title, '') || ' '
                       || COALESCE(p.summary_text, '') || ' '
                       || COALESCE(p.section_path, '') || ' '
                       || regexp_replace(COALESCE(d.file_name, ''), '[^[:alnum:]]+', ' ', 'g'))
                      @@ websearch_to_tsquery('english', :raw_q)
                )
            ),
            diversified AS (
              SELECT *, ROW_NUMBER() OVER (PARTITION BY dv_id ORDER BY score DESC) AS per_doc_rank
              FROM scored
            )
            SELECT id, doc_title, preview, score
            FROM diversified
            WHERE per_doc_rank <= 5
            ORDER BY score DESC
            LIMIT 20
        """), {"or_q": or_query, "raw_q": QUERY, "tenant": TENANT_ID}).mappings().all()
        print(f"  BM25 returned {len(bm25)} rows")
        target_rank = None
        for idx, b in enumerate(bm25, 1):
            marker = "  [*]" if b['id'] == target_id else "   "
            if b['id'] == target_id: target_rank = idx
            doc_name = (b.get('doc_title') or "")[:40]
            preview = (b['preview'] or "")[:90]
            # Strip non-ASCII so Windows cp1252 console can print safely.
            safe_doc = doc_name.encode('ascii', errors='replace').decode('ascii')
            safe_preview = preview.encode('ascii', errors='replace').decode('ascii')
            print(f"  {marker} #{idx:2d} score={b['score']:.3f}  [{safe_doc}]  {safe_preview}")
        if target_rank is None:
            print(f"  !! target chunk {target_id} NOT in BM25 top-20")
        else:
            print(f"  [ok] target chunk ranked #{target_rank} in BM25")

        # ---- Step 6: what does the whole tenant even look like? ----
        print("\n[6] Tenant chunk count summary")
        counts = conn.execute(text("""
            SELECT COUNT(*) AS total_children,
                   COUNT(DISTINCT c.document_version_id) AS distinct_versions
            FROM child_nodes c
            WHERE c.tenant_id = :t
        """), {"t": TENANT_ID}).mappings().first()
        for k, v in counts.items(): _p(k, v)

        print("\n" + "=" * 78)
        print("SUMMARY")
        print("=" * 78)
        if not bm25 or target_rank is None:
            print("  Likely cause: chunk is indexed but BM25 cannot reach it.")
            print("  Check steps [2] and [3] above for filter failures.")
        elif not emb_rows:
            print("  Likely cause: chunk missing from pgvector — dense retrieval skipped it.")
            print("  Hybrid fusion may still surface it via BM25, but reranker will see fewer variants.")
        else:
            print(f"  [ok] Chunk exists, indexed, and reachable by BM25 at rank #{target_rank}.")
            print("  If the running system still refuses, the issue is downstream:")
            print("    - tenant_id used at request time may differ from the chunk's tenant_id")
            print("    - allowed_version_ids / ACL filter may exclude this document_version")
            print("    - rerank may score it below confidence_floor — look for rerank.summary in logs")


if __name__ == "__main__":
    main()
