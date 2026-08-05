"""Convert metadata_json columns from JSON to JSONB.

Revision ID: 20260429_metadata_jsonb
Revises: 20260425_partition_pgvector
Create Date: 2026-04-29

Why
---
Retrieval SQL in app/agent/retrieval.py historically did per-row
`metadata_json::jsonb` casts in the WHERE/SELECT clauses (4 occurrences
around the ACL filter). Per-row casting can't use a GIN index and bills
the planner for the conversion on every row scanned. JSONB at the column
level lets us:

  * Drop those casts in retrieval.py (smaller plan, fewer surprises).
  * Add GIN indexes on JSONB metadata if a future query needs `?` / `@>`
    over acl_tags or similar.

Tables converted
----------------
  * child_nodes              (partitioned; ALTER on parent fans out to all)
  * parent_nodes
  * ingestion_artifacts
  * vector_active_revisions

`langchain_pg_embedding.cmetadata` is already JSONB (done in migration
20260425_partition_pgvector_by_tenant.py). Other JSON columns
(`langchain_pg_collection.cmetadata`, retrieval_log fields, etc.) aren't
in the hot path; leave alone.

Risks / mitigations
-------------------
  * `USING metadata_json::jsonb` does the cast in-place; PG validates each
    value is valid JSON. We've been writing valid JSON via SQLAlchemy
    `JSON` (which dumps via json.dumps), so the cast should be lossless.
  * On large tables this migration rewrites the entire table (PG has to
    rebuild rows because the on-disk format changes). For the partitioned
    `child_nodes` / `parent_nodes` we accept downtime equal to the table-
    size scan; alternative would be a per-partition concurrent rewrite,
    not worth the complexity at current scale.
  * Downgrade flips back to JSON. JSON->JSONB is not idempotent in either
    direction — both ways rewrite the table.
"""

from alembic import op


revision = "20260429_metadata_jsonb"
down_revision = "20260425_partition_pgvector"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE child_nodes ALTER COLUMN metadata_json TYPE JSONB USING metadata_json::jsonb")
    op.execute("ALTER TABLE parent_nodes ALTER COLUMN metadata_json TYPE JSONB USING metadata_json::jsonb")
    op.execute("ALTER TABLE ingestion_artifacts ALTER COLUMN metadata_json TYPE JSONB USING metadata_json::jsonb")
    op.execute("ALTER TABLE vector_active_revisions ALTER COLUMN metadata_json TYPE JSONB USING metadata_json::jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE child_nodes ALTER COLUMN metadata_json TYPE JSON USING metadata_json::json")
    op.execute("ALTER TABLE parent_nodes ALTER COLUMN metadata_json TYPE JSON USING metadata_json::json")
    op.execute("ALTER TABLE ingestion_artifacts ALTER COLUMN metadata_json TYPE JSON USING metadata_json::json")
    op.execute("ALTER TABLE vector_active_revisions ALTER COLUMN metadata_json TYPE JSON USING metadata_json::json")
