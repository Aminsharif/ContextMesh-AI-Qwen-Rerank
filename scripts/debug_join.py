import os
import json
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def check_join():
    if not DATABASE_URL:
        print("DATABASE_URL not found")
        return

    engine = create_engine(DATABASE_URL)
    
    with engine.connect() as conn:
        print("Checking child_nodes and embedding relationship...")
        
        # Get one child_node
        child_res = conn.execute(text("SELECT child_id, keyword_text FROM child_nodes ORDER BY created_at DESC LIMIT 1")).fetchone()
        if not child_res:
            print("No child_nodes found")
            return
            
        child_id = child_res[0]
        print(f"Child ID from child_nodes: {child_id}")
        
        # Try to find it in embeddings
        emb_res = conn.execute(text("""
            SELECT count(*) 
            FROM langchain_pg_embedding 
            WHERE cmetadata->>'child_id' = :cid OR cmetadata->>'chunk_id' = :cid
        """), {"cid": child_id}).scalar()
        
        print(f"Match found in langchain_pg_embedding: {emb_res}")
        
        if emb_res == 0:
            print("JOIN FAILED! Let's see some metadata keys in embeddings...")
            keys_res = conn.execute(text("SELECT cmetadata FROM langchain_pg_embedding LIMIT 1")).fetchone()
            if keys_res:
                print(f"Sample metadata: {keys_res[0]}")

if __name__ == "__main__":
    check_join()
