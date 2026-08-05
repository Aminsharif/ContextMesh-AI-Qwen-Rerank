import time
import os
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.repositories.vector_repository import PgVectorRepository, DenseQueryRequest
from app.ingest.embeddings import get_embeddings_model

def run_test():
    db = SessionLocal()
    settings = get_settings()
    try:
        embedding = get_embeddings_model(db)
        repo = PgVectorRepository(
            connection_string=settings.PGVECTOR_CONNECTION_STRING,
            collection_name=settings.PGVECTOR_COLLECTION_NAME or 'ingest',
            embedding=embedding
        )
        
        # We need a user_id or valid metadata to test GIN indexing
        # From earlier contexts, one file had cmetadata->>'file_name' = 'c136a82f24e24a3cb069d7091f09abb2.pdf'
        
        query = "Increasing Context Window"
        print(f"Executing Vector Search with query: '{query}'")
        
        start = time.perf_counter()
        results = repo.query_dense(DenseQueryRequest(query_text=query, top_k=5, filters={}))
        latency = (time.perf_counter() - start) * 1000
        
        print(f"No filter results: {len(results)} chunks (Latency: {latency:.2f}ms)")
        for i, r in enumerate(results):
            content = r.document.page_content[:150].replace('\n', ' ')
            print(f"  {i+1}: Score={r.score:.4f} | {content}...")
            
    except Exception as e:
        print(f"Test Failed: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    run_test()
