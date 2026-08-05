# -*- coding: utf-8 -*-
"""
test_file_ingestion_api.py
==========================
End-to-end test: file upload API -> chunk creation -> database insertion.

Strategy
--------
Uses FastAPI's built-in TestClient (backed by Starlette's ASGI test transport)
so the server does NOT need to be running separately.

The test also bypasses Redis by calling the indexing worker directly after the
upload, so no RQ worker process is needed either.

Flow tested
-----------
  1. Create an in-process FastAPI TestClient
  2. Login to obtain a Bearer token
  3. Upload a .txt file via POST /api/v1/ingest/documents
  4. Run the indexing worker synchronously (bypasses Redis queue)
  5. Verify Document, IndexingJob, DocumentVersion, ParentNode, ChildNode in DB
  6. Verify the dense-asset vector-manifest was written to disk
  7. Verify the API status endpoint reflects completion

Run with:
    pytest tests/test_file_ingestion_api.py -v -s
or standalone:
    python tests/test_file_ingestion_api.py
"""

import io
import json
import sys
import logging
from pathlib import Path

import pytest

# ── Ensure project root is on sys.path ───────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import select, func

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.document import Document
from app.models.document_version import DocumentVersion
from app.models.indexing_job import IndexingJob
from app.models.ingestion_artifact import IngestionArtifact
from app.models.parent_node import ParentNode
from app.models.child_node import ChildNode
from app.worker.indexing import process_document_indexing

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

settings = get_settings()

# ── Admin credentials from .env ───────────────────────────────────────────────
ADMIN_EMAIL = settings.ADMIN_SEED_EMAIL or "admin@example.com"
ADMIN_PASSWORD = settings.ADMIN_SEED_PASSWORD or "Admin@12345"

# ── Sample document ───────────────────────────────────────────────────────────
SAMPLE_TXT = b"""\
Introduction
============
This is a test document for the ContextMesh-AI ingestion pipeline.

Section 1: Overview
-------------------
The system ingests documents, splits them into chunks, embeds the chunks,
and stores parent and child nodes in PostgreSQL alongside vector embeddings
in pgvector.

Section 2: Details
------------------
Each parent node corresponds to a semantic block of the document.
Child nodes are sub-chunks of those parent blocks, optimised for dense
vector retrieval. The validation gate ensures that the vector count matches
the child-node count before promotion.

Section 3: Architecture
-----------------------
The ingestion pipeline involves several stages:
  raw -> extracted -> normalized -> structured -> sparse_assets
  -> dense_assets -> validation -> promotion

Each stage writes an artifact to disk and records it in the database
so that the pipeline can resume from any stage on failure.

Conclusion
----------
Ingestion is complete when all nodes are active and the document status
is set to "completed". Parent and child nodes will then be available
for hybrid retrieval queries.
"""


def _txt_upload_file(name: str = "test_ingest.txt", content: bytes = SAMPLE_TXT):
    return (name, io.BytesIO(content), "text/plain")


# ── Shared test state (module-level) ─────────────────────────────────────────
class _State:
    document_id: str = ""
    job_id: str = ""
    document_version_id: str = ""


STATE = _State()


# ── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def test_client():
    """In-process FastAPI TestClient – no live server needed."""
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture(scope="module")
def auth_token(test_client):
    """Login and return a Bearer token."""
    resp = test_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, (
        f"Login failed ({resp.status_code}): {resp.text}"
    )
    body = resp.json()
    token = (
        body.get("data", {}).get("tokens", {}).get("access_token")
        or body.get("data", {}).get("access_token")
        or body.get("access_token")
    )
    assert token, f"No access_token in login response: {body}"
    logger.info("[OK] Logged in as %s", ADMIN_EMAIL)
    return token


@pytest.fixture(scope="module")
def auth_headers(auth_token):
    return {"Authorization": f"Bearer {auth_token}"}


# ── Test class ────────────────────────────────────────────────────────────────

class TestFileIngestionAPI:
    """Full ingestion pipeline: upload -> worker -> DB verification."""

    # --------------------------------------------------------------------- 01
    def test_01_health_check(self, test_client):
        """The application root must respond 200."""
        resp = test_client.get("/")
        assert resp.status_code == 200, f"Root returned {resp.status_code}: {resp.text}"
        logger.info("[OK] Root endpoint reachable")

    # --------------------------------------------------------------------- 02
    def test_02_upload_document(self, test_client, auth_headers):
        """POST /api/v1/ingest/documents must return 201 with document_id + job_id."""
        resp = test_client.post(
            "/api/v1/ingest/documents",
            files={"file": _txt_upload_file()},
            headers=auth_headers,
        )
        assert resp.status_code == 201, (
            f"Upload failed ({resp.status_code}):\n{resp.text}"
        )
        body = resp.json()
        assert body.get("success") is True, f"success != True: {body}"
        data = body.get("data", {})
        assert data.get("document_id"), "No document_id in response"
        assert data.get("job_id"), "No job_id in response"
        assert data.get("status") in ("queued", "processing", "completed"), (
            f"Unexpected initial status: {data.get('status')}"
        )

        STATE.document_id = data["document_id"]
        STATE.job_id = data["job_id"]
        logger.info(
            "[OK] Uploaded: document_id=%s job_id=%s status=%s",
            STATE.document_id,
            STATE.job_id,
            data.get("status"),
        )

    # --------------------------------------------------------------------- 03
    def test_03_document_row_in_db(self):
        """Document row must exist in PostgreSQL immediately after upload."""
        db = SessionLocal()
        try:
            doc = db.execute(
                select(Document).where(Document.id == STATE.document_id)
            ).scalars().first()
            assert doc is not None, (
                f"Document {STATE.document_id} not in DB"
            )
            assert doc.file_name == "test_ingest.txt"
            assert doc.file_type == "txt"
            assert doc.file_size > 0
            assert doc.status in ("queued", "processing", "completed", "failed")
            logger.info("[OK] Document row: %s status=%s", doc.id, doc.status)
        finally:
            db.close()

    # --------------------------------------------------------------------- 04
    def test_04_job_row_in_db(self):
        """IndexingJob row must exist in PostgreSQL immediately after upload."""
        db = SessionLocal()
        try:
            job = db.execute(
                select(IndexingJob).where(IndexingJob.id == STATE.job_id)
            ).scalars().first()
            assert job is not None, f"IndexingJob {STATE.job_id} not in DB"
            assert job.document_id == STATE.document_id
            assert job.status in ("pending", "running", "done", "failed")
            logger.info("[OK] Job row: %s status=%s", job.id, job.status)
        finally:
            db.close()

    # --------------------------------------------------------------------- 05
    def test_05_run_worker_synchronously(self):
        """
        Bypass Redis: call the indexing worker directly in-process.
        This is what the RQ background worker would do.
        """
        db = SessionLocal()
        try:
            job = db.execute(
                select(IndexingJob).where(IndexingJob.id == STATE.job_id)
            ).scalars().first()
            if job and job.status == "done":
                logger.info("[SKIP] Job already done – skipping direct worker call")
                return
        finally:
            db.close()

        logger.info("[RUN] Calling process_document_indexing directly ...")
        try:
            process_document_indexing(STATE.document_id, STATE.job_id)
        except AssertionError:
            raise
        except Exception as exc:
            raise AssertionError(f"process_document_indexing raised: {exc}") from exc
        logger.info("[OK] Worker completed without exception")

    # --------------------------------------------------------------------- 06
    def test_06_document_status_completed(self):
        """Document status must be 'completed' with chunk_count > 0."""
        db = SessionLocal()
        try:
            doc = db.execute(
                select(Document).where(Document.id == STATE.document_id)
            ).scalars().first()
            assert doc is not None
            assert doc.status == "completed", (
                f"Document status='{doc.status}'; error='{doc.error_message}'"
            )
            assert (doc.chunk_count or 0) > 0, (
                f"chunk_count={doc.chunk_count!r} expected > 0"
            )
            logger.info(
                "[OK] Document completed: chunk_count=%s", doc.chunk_count
            )
        finally:
            db.close()

    # --------------------------------------------------------------------- 07
    def test_07_job_status_done(self):
        """IndexingJob status must be 'done' after the worker runs."""
        db = SessionLocal()
        try:
            job = db.execute(
                select(IndexingJob).where(IndexingJob.id == STATE.job_id)
            ).scalars().first()
            assert job is not None
            assert job.status == "done", (
                f"Job status='{job.status}'; last_error_code='{job.last_error_code}'"
            )
            logger.info("[OK] Job done: %s", job.id)
        finally:
            db.close()

    # --------------------------------------------------------------------- 08
    def test_08_document_version_created(self):
        """A DocumentVersion must exist in 'validated' or 'promoted' stage."""
        db = SessionLocal()
        try:
            version = db.execute(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == STATE.document_id)
                .order_by(DocumentVersion.created_at.desc())
                .limit(1)
            ).scalars().first()
            assert version is not None, (
                f"No DocumentVersion for document {STATE.document_id}"
            )
            assert version.lifecycle_stage in ("validated", "promoted"), (
                f"lifecycle_stage='{version.lifecycle_stage}'"
            )
            assert version.validation_passed is True, (
                "validation_passed is not True"
            )
            assert (version.parent_count or 0) > 0, "parent_count is 0"
            assert (version.child_count or 0) > 0, "child_count is 0"
            logger.info(
                "[OK] DocumentVersion: v%s stage=%s parents=%s children=%s",
                version.version_no,
                version.lifecycle_stage,
                version.parent_count,
                version.child_count,
            )
            STATE.document_version_id = version.id
        finally:
            db.close()

    # --------------------------------------------------------------------- 09
    def test_09_parent_nodes_in_db(self):
        """ParentNode rows must exist with populated keyword_text and section_path."""
        db = SessionLocal()
        try:
            count = db.execute(
                select(func.count(ParentNode.id)).where(
                    ParentNode.document_id == STATE.document_id,
                    ParentNode.document_version_id == STATE.document_version_id,
                )
            ).scalar_one()
            assert count > 0, (
                f"No ParentNode rows for doc={STATE.document_id} "
                f"ver={STATE.document_version_id}"
            )
            # Spot-check one row
            node = db.execute(
                select(ParentNode).where(
                    ParentNode.document_id == STATE.document_id,
                    ParentNode.document_version_id == STATE.document_version_id,
                ).limit(1)
            ).scalars().first()
            assert node.keyword_text, "ParentNode.keyword_text is empty"
            assert node.section_path, "ParentNode.section_path is empty"
            logger.info(
                "[OK] ParentNodes: count=%d sample_section='%s'",
                count, node.section_path,
            )
        finally:
            db.close()

    # --------------------------------------------------------------------- 10
    def test_10_child_nodes_in_db(self):
        """ChildNode rows must exist with keyword_text and required metadata fields."""
        db = SessionLocal()
        try:
            count = db.execute(
                select(func.count(ChildNode.id)).where(
                    ChildNode.document_id == STATE.document_id,
                    ChildNode.document_version_id == STATE.document_version_id,
                )
            ).scalar_one()
            assert count > 0, (
                f"No ChildNode rows for doc={STATE.document_id} "
                f"ver={STATE.document_version_id}"
            )
            # All keyword_text must be non-NULL (required for BM25 / retrieval smoke)
            null_kw = db.execute(
                select(func.count(ChildNode.id)).where(
                    ChildNode.document_id == STATE.document_id,
                    ChildNode.document_version_id == STATE.document_version_id,
                    ChildNode.keyword_text.is_(None),
                )
            ).scalar_one()
            assert null_kw == 0, (
                f"{null_kw} ChildNode rows have NULL keyword_text"
            )
            # Spot-check metadata_json
            child = db.execute(
                select(ChildNode).where(
                    ChildNode.document_id == STATE.document_id,
                    ChildNode.document_version_id == STATE.document_version_id,
                ).limit(1)
            ).scalars().first()
            meta = child.metadata_json or {}
            assert meta.get("tenant_id"), "tenant_id missing in child metadata_json"
            assert meta.get("document_version_id"), (
                "document_version_id missing in child metadata_json"
            )
            assert meta.get("acl_tags"), "acl_tags missing in child metadata_json"
            assert meta.get("section_path"), "section_path missing in child metadata_json"
            logger.info(
                "[OK] ChildNodes: count=%d sample_child_id='%s'",
                count, child.child_id,
            )
        finally:
            db.close()

    # --------------------------------------------------------------------- 11
    def test_11_vector_manifest_on_disk(self):
        """
        The dense-asset vector manifest must exist on disk and contain
        exactly as many IDs as there are ChildNode rows.
        """
        db = SessionLocal()
        try:
            child_count = db.execute(
                select(func.count(ChildNode.id)).where(
                    ChildNode.document_id == STATE.document_id,
                    ChildNode.document_version_id == STATE.document_version_id,
                )
            ).scalar_one()

            artifact = db.execute(
                select(IngestionArtifact).where(
                    IngestionArtifact.document_id == STATE.document_id,
                    IngestionArtifact.document_version_id == STATE.document_version_id,
                    IngestionArtifact.artifact_stage == "dense_assets",
                    IngestionArtifact.artifact_type == "vector_ids",
                )
            ).scalars().first()

            assert artifact is not None, (
                "No dense_assets/vector_ids artifact row in DB"
            )
            manifest_path = Path(str(artifact.object_uri or ""))
            assert manifest_path.exists(), (
                f"Vector manifest file not on disk: {manifest_path}"
            )
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            vector_count = len(payload.get("ids", []))
            assert vector_count == child_count, (
                f"Vector manifest has {vector_count} IDs but DB has {child_count} ChildNodes"
            )
            logger.info(
                "[OK] Vector manifest matches child count: %d", vector_count
            )
        finally:
            db.close()

    # --------------------------------------------------------------------- 12
    def test_12_api_status_endpoint(self, test_client, auth_headers):
        """GET /api/v1/ingest/documents/{id}/status must return completed."""
        resp = test_client.get(
            f"/api/v1/ingest/documents/{STATE.document_id}/status",
            headers=auth_headers,
        )
        assert resp.status_code == 200, (
            f"Status endpoint failed ({resp.status_code}): {resp.text}"
        )
        data = resp.json().get("data", {})
        assert data.get("status") == "completed", (
            f"API reports status='{data.get('status')}'"
        )
        assert (data.get("chunk_count") or 0) > 0, (
            "API reports chunk_count=0"
        )
        logger.info(
            "[OK] API status: status=%s chunk_count=%s",
            data.get("status"),
            data.get("chunk_count"),
        )


# ── Standalone runner ─────────────────────────────────────────────────────────

def _run_standalone():
    """Run all tests in-process without pytest."""
    # Force UTF-8 on Windows consoles
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    from fastapi.testclient import TestClient
    from app.main import app

    print("\n" + "=" * 65)
    print("  ContextMesh-AI  File Ingestion Pipeline Test")
    print("=" * 65 + "\n")

    client = TestClient(app, raise_server_exceptions=False)
    suite = TestFileIngestionAPI()

    # -- login --
    print("[AUTH] Logging in as", ADMIN_EMAIL, "...")
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    if resp.status_code != 200:
        print(f"[FAIL] Login failed ({resp.status_code}): {resp.text}")
        return
    body = resp.json()
    token = (
        body.get("data", {}).get("tokens", {}).get("access_token")
        or body.get("data", {}).get("access_token")
        or body.get("access_token")
    )
    if not token:
        print(f"[FAIL] No token: {body}")
        return
    headers = {"Authorization": f"Bearer {token}"}
    print(f"[OK] Login successful\n")

    steps = [
        ("Health check",           lambda: suite.test_01_health_check(client)),
        ("Upload document",        lambda: suite.test_02_upload_document(client, headers)),
        ("Document row in DB",     lambda: suite.test_03_document_row_in_db()),
        ("Job row in DB",          lambda: suite.test_04_job_row_in_db()),
        ("Run worker",             lambda: suite.test_05_run_worker_synchronously()),
        ("Document = completed",   lambda: suite.test_06_document_status_completed()),
        ("Job = done",             lambda: suite.test_07_job_status_done()),
        ("DocumentVersion",        lambda: suite.test_08_document_version_created()),
        ("ParentNodes in DB",      lambda: suite.test_09_parent_nodes_in_db()),
        ("ChildNodes in DB",       lambda: suite.test_10_child_nodes_in_db()),
        ("Vector manifest on disk",lambda: suite.test_11_vector_manifest_on_disk()),
        ("API status endpoint",    lambda: suite.test_12_api_status_endpoint(client, headers)),
    ]

    passed = failed = 0
    for name, fn in steps:
        print(f"  >> {name} ...", end=" ", flush=True)
        try:
            fn()
            print("PASS")
            passed += 1
        except AssertionError as exc:
            print(f"FAIL\n       {exc}")
            failed += 1
        except Exception as exc:
            print(f"ERROR\n       {type(exc).__name__}: {exc}")
            failed += 1

    print(f"\n{'=' * 65}")
    print(f"  Results: {passed} passed  {failed} failed  (total {passed+failed})")
    print("=" * 65 + "\n")


if __name__ == "__main__":
    _run_standalone()
