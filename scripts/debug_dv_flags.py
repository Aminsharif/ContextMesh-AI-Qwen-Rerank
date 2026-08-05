import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def check_dv():
    if not DATABASE_URL:
        print("DATABASE_URL not found")
        return

    engine = create_engine(DATABASE_URL)
    
    with engine.connect() as conn:
        print("Checking recent document_versions...")
        sql = text("""
            SELECT id, validation_passed, dense_asset_ready, sparse_asset_ready, lifecycle_stage, promotion_status
            FROM document_versions
            ORDER BY created_at DESC
            LIMIT 5
        """)
        results = conn.execute(sql).all()
        for r in results:
            print(f"ID: {r.id}")
            print(f"  validation_passed: {r.validation_passed}")
            print(f"  dense_asset_ready: {r.dense_asset_ready}")
            print(f"  sparse_asset_ready: {r.sparse_asset_ready}")
            print(f"  lifecycle_stage: {r.lifecycle_stage}")
            print(f"  promotion_status: {r.promotion_status}")
            print("-" * 20)

if __name__ == "__main__":
    check_dv()
