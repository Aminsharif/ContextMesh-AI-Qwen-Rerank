"""
Backfill `document_title` into existing chunk metadata.

Why: The retrieval SQL joins documents.file_name at query time to keep the
BM25 scoring stable, but downstream code (citation rendering, traceability
checks, UI tooltips) reads `metadata_json -> document_title` directly. Any
chunk ingested before this key was added shows up as blank.

What: For every child_node whose metadata_json is missing or has an empty
`document_title`, set it from the parent documents.file_name. Same for
parent_nodes. Same for the pgvector langchain_pg_embedding.cmetadata rows.

Safe to run repeatedly (idempotent via the WHERE clause).
"""
import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")


def _report(engine, label: str, sql: str, params: dict | None = None):
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        conn.commit()
        print(f"  {label}: rowcount={result.rowcount}")


def run() -> None:
    if not DATABASE_URL:
        print("DATABASE_URL not found in environment")
        return

    print(f"Connecting to {DATABASE_URL}")
    engine = create_engine(DATABASE_URL)

    # child_nodes.metadata_json and parent_nodes.metadata_json are `json`, not
    # `jsonb`, so we cast into jsonb for jsonb_set/`?` and cast back to json on
    # write. We also use `->>` only (works on json too) for the empty-string
    # check so the WHERE clause stays type-safe.
    print("Backfilling document_title on child_nodes.metadata_json...")
    _report(
        engine,
        "child_nodes",
        """
        UPDATE child_nodes AS cn
        SET metadata_json = jsonb_set(
            COALESCE(cn.metadata_json::jsonb, '{}'::jsonb),
            '{document_title}',
            to_jsonb(COALESCE(d.file_name, '')),
            true
        )::json
        FROM documents AS d
        WHERE cn.document_id = d.id
          AND COALESCE(cn.metadata_json->>'document_title', '') = ''
        """,
    )

    print("Backfilling document_title on parent_nodes.metadata_json...")
    _report(
        engine,
        "parent_nodes",
        """
        UPDATE parent_nodes AS pn
        SET metadata_json = jsonb_set(
            COALESCE(pn.metadata_json::jsonb, '{}'::jsonb),
            '{document_title}',
            to_jsonb(COALESCE(d.file_name, '')),
            true
        )::json
        FROM documents AS d
        WHERE pn.document_id = d.id
          AND COALESCE(pn.metadata_json->>'document_title', '') = ''
        """,
    )

    # pgvector (langchain_pg_embedding.cmetadata) is a separate store. It's
    # keyed by document_id inside cmetadata, not via FK, so we join on that.
    print("Backfilling document_title on langchain_pg_embedding.cmetadata...")
    _report(
        engine,
        "langchain_pg_embedding",
        """
        UPDATE langchain_pg_embedding AS e
        SET cmetadata = jsonb_set(
            COALESCE(e.cmetadata, '{}'::jsonb),
            '{document_title}',
            to_jsonb(COALESCE(d.file_name, '')),
            true
        )
        FROM documents AS d
        WHERE (e.cmetadata->>'document_id')::text = d.id::text
          AND COALESCE(e.cmetadata->>'document_title', '') = ''
        """,
    )

    # Sanity check: how many rows are still missing the key?
    with engine.connect() as conn:
        for table, column in (
            ("child_nodes", "metadata_json"),
            ("parent_nodes", "metadata_json"),
            ("langchain_pg_embedding", "cmetadata"),
        ):
            missing = conn.execute(
                text(
                    f"""
                    SELECT count(*)
                    FROM {table}
                    WHERE COALESCE({column}->>'document_title', '') = ''
                    """
                )
            ).scalar()
            print(f"  post-backfill missing document_title on {table}: {missing}")

    print("Done.")


if __name__ == "__main__":
    run()
