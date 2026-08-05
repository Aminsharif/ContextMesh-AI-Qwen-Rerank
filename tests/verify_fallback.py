import time
import sys
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.database import SessionLocal
from app.models.document import Document
from app.models.indexing_job import IndexingJob
from app.queue.redis_queue import enqueue_document_indexing
from sqlalchemy import select

def verify():
    print("Starting Fallback Verification...")
    db = SessionLocal()
    try:
        # 1. Create a dummy document
        doc = Document(
            user_id="d4f8a53d-41e8-45d6-8223-b9015b11940c", # admin user id
            file_name="fallback_test.txt",
            file_type="txt",
            file_size=100,
            status="queued"
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        
        job = IndexingJob(
            document_id=doc.id,
            status="pending"
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        
        print(f"Created doc_id={doc.id} job_id={job.id}")

        # 2. Trigger enqueue (this should trigger fallback if no worker is running)
        print("Triggering enqueue (should use local fallback)...")
        job_id = enqueue_document_indexing(doc.id, job.id, priority=1)
        print(f"Enqueue result: {job_id}")

        # 3. Poll for completion
        print("Polling for status change to 'completed'...")
        max_retries = 30
        for i in range(max_retries):
            db.expire_all()
            updated_doc = db.execute(select(Document).where(Document.id == doc.id)).scalars().first()
            print(f"  Attempt {i+1}: status={updated_doc.status}")
            if updated_doc.status == "completed":
                print("SUCCESS: Ingestion completed via local fallback!")
                return True
            if updated_doc.status == "failed":
                print(f"FAILURE: Ingestion failed: {updated_doc.error_message}")
                return False
            time.sleep(2)
            
        print("FAILURE: Timed out waiting for status change.")
        return False
        
    finally:
        db.close()

if __name__ == "__main__":
    if verify():
        sys.exit(0)
    else:
        sys.exit(1)
