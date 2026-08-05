import os
import json
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def check_logs():
    if not DATABASE_URL:
        print("DATABASE_URL not found")
        return

    engine = create_engine(DATABASE_URL)
    
    with engine.connect() as conn:
        print("Checking recent retrieval_logs...")
        sql = text("""
            SELECT id, query_text, request_flags, bm25_hit_count, created_at
            FROM retrieval_logs
            ORDER BY created_at DESC
            LIMIT 5
        """)
        results = conn.execute(sql).all()
        for r in results:
            print(f"ID: {r.id}, Created: {r.created_at}")
            print(f"  Query: {r.query_text}")
            flags = r.request_flags if isinstance(r.request_flags, dict) else json.loads(r.request_flags or "{}")
            print(f"  Mode: {flags.get('retrieval_mode')}")
            print(f"  Intent: {flags.get('query_intent')}")
            print(f"  BM25 Hit Count (column): {r.bm25_hit_count}")
            
            # Count hits in hits table using CORRECT column 'hit_stage'
            hits_sql = text("SELECT count(*) FROM retrieval_log_hits WHERE retrieval_log_id = :log_id AND hit_stage = 'bm25_child'")
            bm25_hits = conn.execute(hits_sql, {"log_id": r.id}).scalar()
            print(f"  BM25 Hits in hits table: {bm25_hits}")
            print("-" * 20)

if __name__ == "__main__":
    check_logs()
