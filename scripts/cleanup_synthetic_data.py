"""Wipe synthetic load-test data.

Removes everything created by load_synthetic_data.py: chunks, embeddings,
document_versions, documents, and the loadtest-tenant- users.

Usage:
    PYTHONPATH=. venv/python.exe scripts/cleanup_synthetic_data.py
"""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg2  # noqa: E402

from app.core.config import get_settings  # noqa: E402

TENANT_EMAIL_PREFIX = "loadtest-tenant-"


def cleanup() -> None:
    s = get_settings()
    raw = s.PGVECTOR_CONNECTION_STRING.replace("postgresql+psycopg2://", "postgresql://")
    raw = raw.replace("postgresql+asyncpg://", "postgresql://")
    conn = psycopg2.connect(raw)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM users WHERE email LIKE %s",
                (f"{TENANT_EMAIL_PREFIX}%",),
            )
            user_ids = [row[0] for row in cur.fetchall()]
            if not user_ids:
                print("cleanup: no synthetic tenants found")
                return
            print(f"cleanup: removing {len(user_ids)} synthetic tenants and their data")

            cur.execute("DELETE FROM child_nodes WHERE tenant_id = ANY(%s)", (user_ids,))
            print(f"cleanup: deleted {cur.rowcount:,} child_nodes rows")

            cur.execute("DELETE FROM langchain_pg_embedding WHERE tenant_id = ANY(%s)", (user_ids,))
            print(f"cleanup: deleted {cur.rowcount:,} langchain_pg_embedding rows")

            cur.execute("DELETE FROM document_versions WHERE tenant_id = ANY(%s)", (user_ids,))
            print(f"cleanup: deleted {cur.rowcount:,} document_versions rows")

            cur.execute("DELETE FROM documents WHERE user_id = ANY(%s)", (user_ids,))
            print(f"cleanup: deleted {cur.rowcount:,} documents rows")

            cur.execute("DELETE FROM users WHERE id = ANY(%s)", (user_ids,))
            print(f"cleanup: deleted {cur.rowcount} users rows")

        conn.commit()
        print("cleanup: done")
    finally:
        conn.close()


if __name__ == "__main__":
    cleanup()
