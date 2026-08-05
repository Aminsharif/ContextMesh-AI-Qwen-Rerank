import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.exceptions import AppException
from app.schemas.common import ResponseModel
from app.schemas.documents import (
    DocumentIngestStatusResponse,
    DocumentListItem,
    DocumentListResponse,
    DocumentReindexResponse,
    DocumentRenameRequest,
    DocumentStatsResponse,
    DocumentStatusResponse,
    DocumentUploadResponse,
    DocumentUrlIngestResponse,
    DocumentVersionListItem,
)
from app.schemas.ingest import IngestionRequest
from app.services.ingest_service import IngestService
from app.utils.responses import success_response


router = APIRouter()
logger = logging.getLogger(__name__)


def _resolve_user_id(current_user, user_id: Optional[str]) -> str:
    resolved = user_id or current_user.id
    if user_id and user_id != current_user.id:
        raise AppException("Not authorized for this user", 403, "forbidden")
    return resolved




@router.post("/documents", response_model=ResponseModel, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    document, job = await service.upload_document(current_user.id, file)
    response = DocumentUploadResponse(
        document_id=document.id,
        job_id=job.id,
        status=document.status,
        file_name=document.file_name,
        file_type=document.file_type,
        file_size=document.file_size,
    )
    logger.info("documents.upload success document_id=%s job_id=%s user_id=%s", document.id, job.id, current_user.id)
    return success_response(response, "Document upload queued")


@router.get("/documents/{document_id}/status", response_model=ResponseModel)
def get_document_status(
    document_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    document = service.get_status(current_user.id, document_id)
    response = DocumentStatusResponse(
        document_id=document.id,
        status=document.status,
        progress_percent=document.progress_percent,
        chunk_count=document.chunk_count,
        error_message=document.error_message,
    )
    logger.info("documents.status document_id=%s user_id=%s", document.id, current_user.id)
    return success_response(response, "Document status loaded")


@router.get("/documents/{document_id}/versions", response_model=ResponseModel)
def list_document_versions(
    document_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    versions = service.list_document_versions(current_user.id, document_id)
    response = [
        DocumentVersionListItem(
            id=version.id,
            version_no=version.version_no,
            is_active=bool(version.is_active),
            validation_passed=bool(version.validation_passed),
            lifecycle_stage=str(version.lifecycle_stage or ""),
            promotion_status=str(version.promotion_status or ""),
            created_at=version.created_at,
        )
        for version in versions
    ]
    logger.info("documents.versions document_id=%s user_id=%s count=%s", document_id, current_user.id, len(response))
    return success_response(response, "Document versions loaded")


@router.get("/documents", response_model=ResponseModel)
def list_documents(
    search: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    sort: str = Query("created_at"),
    order: str = Query("desc"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    if status_filter:
        status_filter = status_filter.lower()
    sort_value = sort if sort in {"created_at", "updated_at"} else "created_at"
    order_value = order if order in {"asc", "desc"} else "desc"
    documents, total = service.list_documents(
        current_user.id,
        search,
        status_filter,
        limit,
        offset,
        sort_value,
        order_value,
    )
    items = [
        DocumentListItem(
            id=document.id,
            file_name=document.file_name,
            file_type=document.file_type,
            file_size=document.file_size,
            source_url=document.source_url,
            status=document.status,
            progress_percent=document.progress_percent,
            chunk_count=document.chunk_count,
            error_message=document.error_message,
            created_at=document.created_at,
            updated_at=document.updated_at,
        )
        for document in documents
    ]
    response = DocumentListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )
    logger.info("documents.list user_id=%s total=%s", current_user.id, total)
    return success_response(response, "Documents loaded")


@router.get("/documents/stats", response_model=ResponseModel)
def get_document_stats(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    stats = service.get_stats(current_user.id)
    response = DocumentStatsResponse(**stats)
    logger.info("documents.stats user_id=%s", current_user.id)
    return success_response(response, "Document stats loaded")


@router.post("/documents/{document_id}/reindex", response_model=ResponseModel)
def reindex_document(
    document_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    document, job = service.reindex_document(current_user.id, document_id)
    response = DocumentReindexResponse(
        document_id=document.id,
        job_id=job.id,
        status=document.status,
    )
    logger.info("documents.reindex document_id=%s job_id=%s user_id=%s", document.id, job.id, current_user.id)
    return success_response(response, "Document reindex queued")


@router.post("/documents/{document_id}/rollback/{target_version_id}", response_model=ResponseModel)
def rollback_document_version(
    document_id: str,
    target_version_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    document = service.rollback_document_version(current_user.id, document_id, target_version_id)
    logger.info(
        "documents.rollback document_id=%s target_version_id=%s user_id=%s",
        document.id,
        target_version_id,
        current_user.id,
    )
    return success_response(
        {"document_id": document.id, "latest_version_id": document.latest_version_id},
        "Document version rolled back",
    )


@router.post("/documents/{document_id}/promote/{target_version_id}", response_model=ResponseModel)
def promote_document_version(
    document_id: str,
    target_version_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    document = service.promote_document_version(current_user.id, document_id, target_version_id)
    logger.info(
        "documents.promote document_id=%s target_version_id=%s user_id=%s",
        document.id,
        target_version_id,
        current_user.id,
    )
    return success_response(
        {"document_id": document.id, "latest_version_id": document.latest_version_id},
        "Document version promoted",
    )


@router.delete("/documents/{document_id}", response_model=ResponseModel)
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    service.delete_document(
        current_user.id,
        document_id,
        is_admin=bool(getattr(current_user, "role", "") == "admin"),
    )
    logger.info("documents.delete document_id=%s user_id=%s", document_id, current_user.id)
    return success_response({"document_id": document_id}, "Document deleted")


@router.patch("/documents/{document_id}/rename", response_model=ResponseModel)
def rename_document(
    document_id: str,
    payload: DocumentRenameRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    document = service.rename_document(current_user.id, document_id, payload.file_name)
    response = DocumentListItem(
        id=document.id,
        file_name=document.file_name,
        file_type=document.file_type,
        file_size=document.file_size,
        source_url=document.source_url,
        status=document.status,
        progress_percent=document.progress_percent,
        chunk_count=document.chunk_count,
        error_message=document.error_message,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )
    logger.info("documents.rename document_id=%s user_id=%s", document.id, current_user.id)
    return success_response(response, "Document renamed")


@router.post("/documents/ingest", response_model=ResponseModel, status_code=status.HTTP_200_OK)
async def start_document_ingest_job(
    request: IngestionRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    user_id = _resolve_user_id(current_user, request.user_id)
    try:
        service = IngestService(db)
        document, job = service.ingest_url(user_id, request)
        response = DocumentUrlIngestResponse(
            document_id=document.id,
            job_id=job.id,
            status=document.status,
            progress_percent=document.progress_percent,
            file_name=document.file_name,
            file_type=document.file_type,
            file_size=document.file_size,
            source_url=document.source_url,
        )
        logger.info("documents.ingest queued document_id=%s job_id=%s user_id=%s", document.id, job.id, user_id)
        return success_response(response, "Ingestion job started")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("documents.ingest error user_id=%s error=%s", user_id, exc)
        raise AppException("Ingestion request failed", 400, "ingest_failed") from exc


@router.get("/documents/ingest/jobs/{job_id}", response_model=ResponseModel)
async def get_document_ingest_status(
    job_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    job = service.job_repo.get_by_id(job_id)
    if not job:
        raise AppException("Job not found", 404, "job_not_found")

    document = service.get_status(current_user.id, job.document_id)
    response = DocumentIngestStatusResponse(
        job_id=job.id,
        status=document.status,
        progress_percent=document.progress_percent,
        result=None,
        error=document.error_message,
        created_at=job.created_at,
        updated_at=document.updated_at,
    )
    return success_response(response, "Job status loaded")


@router.get("/documents/ops/dashboard", response_model=ResponseModel)
def enterprise_ops_dashboard(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    payload = service.get_enterprise_ops_dashboard(current_user.id)
    logger.info("documents.ops.dashboard user_id=%s", current_user.id)
    return success_response(payload, "Enterprise ops dashboard loaded")


@router.post("/documents/ops/retention/run", response_model=ResponseModel)
def run_retention_policy(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    payload = service.apply_retention_policy(current_user.id)
    logger.info("documents.ops.retention user_id=%s updated=%s", current_user.id, payload.get("updated_versions"))
    return success_response(payload, "Retention policy applied")


@router.get("/documents/ops/disaster-recovery", response_model=ResponseModel)
def disaster_recovery_playbook(
    document_id: str | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service = IngestService(db)
    payload = service.build_disaster_recovery_plan(current_user.id, document_id=document_id)
    logger.info("documents.ops.dr user_id=%s", current_user.id)
    return success_response(payload, "Disaster recovery playbook loaded")


@router.get("/documents/ops/schema-evolution-policy", response_model=ResponseModel)
def schema_evolution_policy(
    current_user=Depends(get_current_user),
):
    settings = get_settings()
    payload = {
        "parser_version": str(getattr(settings, "PARSER_VERSION", "v1")),
        "metadata_schema_version": str(getattr(settings, "METADATA_SCHEMA_VERSION", "v1")),
        "sparse_schema_version": str(getattr(settings, "SPARSE_SCHEMA_VERSION", "v1")),
        "retrieval_policy_version": str(getattr(settings, "RETRIEVAL_POLICY_VERSION", "v1")),
        "schema_evolution_policy": str(getattr(settings, "ENTERPRISE_SCHEMA_EVOLUTION_POLICY", "backward_compatible_readers")),
        "schema_migration_mode": str(getattr(settings, "ENTERPRISE_SCHEMA_MIGRATION_MODE", "version_aware_reindex")),
    }
    logger.info("documents.ops.schema_policy user_id=%s", current_user.id)
    return success_response(payload, "Schema evolution policy loaded")
