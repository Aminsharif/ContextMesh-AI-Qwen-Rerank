import argparse
import sys
from pathlib import Path

# Add the project root to sys.path to resolve the 'app' module
project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.append(project_root)


from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.exceptions import AppException
from app.models.document import Document
from app.services.ingest_service import IngestService


def _parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--document-id", required=True)
    parser.add_argument("--resume-from", default="raw")
    return parser.parse_args()


def main():
    args = _parse_args()
    db = SessionLocal()
    try:
        document = (
            db.execute(select(Document).where(Document.id == args.document_id))
            .scalars()
            .first()
        )
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        service = IngestService(db)
        _document, job = service.reindex_document(document.user_id, document.id)
        job.resume_from_stage = str(args.resume_from or "raw")
        service.job_repo.update(job)
        print(f"queued:{document.id}:{job.id}:{job.resume_from_stage}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
