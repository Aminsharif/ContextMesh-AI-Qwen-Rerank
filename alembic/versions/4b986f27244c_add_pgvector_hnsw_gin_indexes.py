"""add_pgvector_hnsw_gin_indexes

Revision ID: 4b986f27244c
Revises: a8ee31b10d49
Create Date: 2026-04-18 12:26:59.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4b986f27244c'
down_revision: Union[str, None] = 'a8ee31b10d49'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 0. Ensure the LangChain pgvector tables exist before we ALTER them.
    # langchain_postgres creates `langchain_pg_collection` and
    # `langchain_pg_embedding` lazily the first time the vector store is
    # used at runtime — they're NOT created by any prior migration. A
    # fresh CI database (or any environment where ingestion hasn't run
    # yet) therefore has no tables for the ALTERs below to touch, and
    # `alembic upgrade head` blows up with "relation does not exist".
    # Materializing the tables here makes this migration self-contained:
    # it works on a clean DB, on a DB where langchain already created
    # them, and on any subsequent re-run.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
        CREATE TABLE IF NOT EXISTS langchain_pg_collection (
            name VARCHAR,
            cmetadata JSON,
            uuid UUID PRIMARY KEY
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS langchain_pg_embedding (
            collection_id UUID REFERENCES langchain_pg_collection(uuid),
            embedding VECTOR,
            document TEXT,
            cmetadata JSON,
            custom_id VARCHAR,
            uuid UUID PRIMARY KEY
        )
    """)
    # The collection_id index used to be created by migration 0001; the
    # later partition migration (20260425_partition_pgvector_by_tenant)
    # tries to rename it during cutover. Materialize it here so a fresh
    # DB has the index in place by the time that rename fires.
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_langchain_pg_embedding_collection_id "
        "ON langchain_pg_embedding (collection_id)"
    )

    # 1. Convert cmetadata to JSONB for high-performance GIN indexing
    op.execute("ALTER TABLE langchain_pg_embedding ALTER COLUMN cmetadata TYPE JSONB USING cmetadata::jsonb")
    
    # 2. Create GIN Index
    op.execute("CREATE INDEX IF NOT EXISTS idx_langchain_pg_embedding_cmetadata_gin ON langchain_pg_embedding USING gin (cmetadata jsonb_path_ops)")
    
    # 3. Enforce 384-dimension limit to support HNSW (assuming text-embedding config model size)
    op.execute("ALTER TABLE langchain_pg_embedding ALTER COLUMN embedding TYPE vector(384)")
    
    # 4. Create HNSW index using vector_cosine_ops
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_langchain_pg_embedding_hnsw 
        ON langchain_pg_embedding 
        USING hnsw (embedding vector_cosine_ops) 
        WITH (m = 16, ef_construction = 64)
    """)


def downgrade() -> None:
    # Drop indices
    op.execute("DROP INDEX IF EXISTS idx_langchain_pg_embedding_hnsw")
    op.execute("DROP INDEX IF EXISTS idx_langchain_pg_embedding_cmetadata_gin")
    
    # Revert vector and JSON type casting
    op.execute("ALTER TABLE langchain_pg_embedding ALTER COLUMN embedding TYPE vector")
    op.execute("ALTER TABLE langchain_pg_embedding ALTER COLUMN cmetadata TYPE JSON USING cmetadata::json")
