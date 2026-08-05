import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def debug_lexical():
    if not DATABASE_URL:
        print("DATABASE_URL not found")
        return

    engine = create_engine(DATABASE_URL)
    
    with engine.connect() as conn:
        query_text = "what is amin sharif phone number"
        tenant_id = "d4f8a53d-41e8-45d6-8223-b9015b11940c"
        top_k = 20

        print(f"\nTesting exact query used in retriever...")
        # Note the '||' which might be the bug if it's meant to be '|' for tsquery OR
        # However, I previously used @@ (websearch_to_tsquery(...) || plainto_tsquery(...))
        
        sql = text("""
            SELECT
                c.keyword_text AS document,
                c.metadata_json AS cmetadata,
                (
                    ts_rank_cd(
                        setweight(to_tsvector('simple', COALESCE(c.keyword_text, '')), 'A')
                        || setweight(to_tsvector('simple', COALESCE(c.title, '')), 'B'),
                        websearch_to_tsquery('simple', :query_text)
                    )
                ) AS lexical_score
            FROM child_nodes AS c
            JOIN document_versions AS dv ON dv.id = c.document_version_id
            LEFT JOIN parent_nodes AS p
              ON p.parent_id = c.parent_id
             AND p.document_version_id = c.document_version_id
            WHERE c.tenant_id = :tenant_id
              AND dv.validation_passed = true
              AND (
                    to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, '') || ' ' || COALESCE(p.summary_text, '') || ' ' || COALESCE(p.section_path, ''))
                    @@ (websearch_to_tsquery('simple', :query_text) || plainto_tsquery('simple', :query_text))
                  )
            LIMIT :top_k
        """)

        try:
            results = conn.execute(sql, {"query_text": query_text, "tenant_id": tenant_id, "top_k": top_k}).all()
            print(f"Results with '||': {len(results)}")
        except Exception as e:
            print(f"Error with '||': {e}")

        print("\nTesting correction with '|' instead of '||' for tsquery OR...")
        sql_fix = text("""
            SELECT
                count(*)
            FROM child_nodes AS c
            JOIN document_versions AS dv ON dv.id = c.document_version_id
            LEFT JOIN parent_nodes AS p
              ON p.parent_id = c.parent_id
             AND p.document_version_id = c.document_version_id
            WHERE c.tenant_id = :tenant_id
              AND dv.validation_passed = true
              AND (
                    to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, '') || ' ' || COALESCE(p.summary_text, '') || ' ' || COALESCE(p.section_path, ''))
                    @@ (websearch_to_tsquery('simple', :query_text) | plainto_tsquery('simple', :query_text))
                  )
        """)
        try:
            count = conn.execute(sql_fix, {"query_text": query_text, "tenant_id": tenant_id}).scalar()
            print(f"Results with '|': {count}")
        except Exception as e:
            print(f"Error with '|': {e}")

if __name__ == "__main__":
    debug_lexical()
