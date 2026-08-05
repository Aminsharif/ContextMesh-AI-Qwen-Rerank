"""
Backfill child_nodes.body_text from langchain_pg_embedding.document.

Why: The body_text column was added in migration 20260424_add_body_text
to give BM25 retrieval the raw chunk body (so the reranker can score it)
instead of the BM25-optimized keyword_text blob. Existing ingested rows
have body_text = NULL; this script populates them by joining to pgvector
on the cmetadata -> chunk_id key.

Safe to run repeatedly — the WHERE clause only touches rows where
body_text IS NULL. If a chunk is missing from pgvector for any reason
(old rows that predate the langchain store, failed indexing), body_text
stays NULL and the retriever keeps falling back to keyword_text.
"""
import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")


def run() -> None:
    if not DATABASE_URL:
        print("DATABASE_URL not found in environment")
        return

    print(f"Connecting to {DATABASE_URL}")
    engine = create_engine(DATABASE_URL)

    with engine.connect() as conn:
        missing_before = conn.execute(
            text("SELECT count(*) FROM child_nodes WHERE body_text IS NULL")
        ).scalar()
        print(f"  rows with NULL body_text before: {missing_before}")

    # Batched update so a single transaction doesn't lock the whole table
    # and blow memory on large corpora. 5k rows/batch keeps WAL volume sane.
    batch_size = 5000
    total_updated = 0
    while True:
        with engine.begin() as conn:
            result = conn.execute(
                text(
                    """
                    WITH victims AS (
                        SELECT c.id
                        FROM child_nodes c
                        WHERE c.body_text IS NULL
                        LIMIT :batch
                    ),
                    pulled AS (
                        SELECT c.id, e.document AS body_text
                        FROM victims v
                        JOIN child_nodes c ON c.id = v.id
                        JOIN langchain_pg_embedding e
                          ON e.cmetadata->>'chunk_id' = c.child_id
                    )
                    UPDATE child_nodes AS cn
                    SET body_text = pulled.body_text
                    FROM pulled
                    WHERE cn.id = pulled.id
                    """
                ),
                {"batch": batch_size},
            )
            updated = result.rowcount or 0
        total_updated += updated
        print(f"  batch updated: {updated} (running total: {total_updated})")
        if updated < batch_size:
            break

    with engine.connect() as conn:
        missing_after = conn.execute(
            text("SELECT count(*) FROM child_nodes WHERE body_text IS NULL")
        ).scalar()
        # Rows that remain NULL are chunks without a corresponding pgvector
        # entry — broken ingests, deleted documents still in child_nodes,
        # etc. The retriever's keyword_text fallback keeps them usable.
        print(f"  rows with NULL body_text after:  {missing_after}")
        print(f"  (remaining nulls = chunks missing from langchain_pg_embedding)")


if __name__ == "__main__":
    run()
