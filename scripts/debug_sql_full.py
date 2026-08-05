import os
import json
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def debug_sql_full():
    if not DATABASE_URL:
        print("DATABASE_URL not found")
        return

    engine = create_engine(DATABASE_URL)
    
    # EXACT params from a failed run (if I had them, but let's guess)
    tenant_id = "d4f8a53d-41e8-45d6-8223-b9015b11940c"
    query = "Amin Sharif phone number" 
    
    with engine.connect() as conn:
        print(f"Debugging SQL for query: {query}")
        
        # 1. Check if the child_node exists for this tenant
        child_exists = conn.execute(text("SELECT count(*) FROM child_nodes WHERE tenant_id = :tid"), {"tid": tenant_id}).scalar()
        print(f"Total child_nodes for tenant: {child_exists}")
        
        # 2. Check document_versions status
        dv_status = conn.execute(text("""
            SELECT id, validation_passed, lifecycle_stage, soft_deleted, legal_hold
            FROM document_versions 
            WHERE tenant_id = :tid 
            ORDER BY created_at DESC LIMIT 1
        """), {"tid": tenant_id}).fetchone()
        print(f"Latest doc version status: {dv_status}")
        
        # 3. Test the TSQUERY matching
        match_test = conn.execute(text("""
            SELECT count(*)
            FROM child_nodes AS c
            JOIN document_versions AS dv ON dv.id = c.document_version_id
            LEFT JOIN langchain_pg_embedding AS e ON (e.cmetadata->>'child_id' = c.child_id OR e.cmetadata->>'chunk_id' = c.child_id)
            WHERE c.tenant_id = :tid
              AND (
                to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, '') || ' ' || COALESCE(e.document, ''))
                @@ (websearch_to_tsquery('simple', :q)::tsquery | plainto_tsquery('simple', :q)::tsquery)
              )
        """), {"tid": tenant_id, "q": query}).scalar()
        print(f"Matches found with TSQUERY (simplified): {match_test}")
        
        if match_test == 0:
            print("Trying with just 'Amin Sharif'...")
            match_test_simple = conn.execute(text("""
                SELECT count(*)
                FROM child_nodes AS c
                JOIN document_versions AS dv ON dv.id = c.document_version_id
                LEFT JOIN langchain_pg_embedding AS e ON (e.cmetadata->>'child_id' = c.child_id OR e.cmetadata->>'chunk_id' = c.child_id)
                WHERE c.tenant_id = :tid
                  AND (
                    to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, '') || ' ' || COALESCE(e.document, ''))
                    @@ (websearch_to_tsquery('simple', 'Amin Sharif'))
                  )
            """), {"tid": tenant_id}).scalar()
            print(f"Matches found with 'Amin Sharif': {match_test_simple}")

if __name__ == "__main__":
    debug_sql_full()
