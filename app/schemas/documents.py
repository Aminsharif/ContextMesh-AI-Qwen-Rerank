from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DocumentUploadResponse(BaseModel):
    document_id: str = Field(...)
    job_id: str = Field(...)
    status: str = Field(...)
    file_name: str = Field(...)
    file_type: str = Field(...)
    file_size: int = Field(...)


class DocumentStatusResponse(BaseModel):
    document_id: str = Field(...)
    status: str = Field(...)
    progress_percent: float = Field(...)
    chunk_count: int | None = Field(...)
    error_message: str | None = Field(...)


class DocumentReindexResponse(BaseModel):
    document_id: str = Field(...)
    job_id: str = Field(...)
    status: str = Field(...)


class DocumentListItem(BaseModel):
    id: str = Field(...)
    file_name: str = Field(...)
    file_type: str = Field(...)
    file_size: int = Field(...)
    source_url: str | None = Field(default=None)
    status: str = Field(...)
    progress_percent: int = Field(...)
    chunk_count: int | None = Field(...)
    error_message: str | None = Field(...)
    created_at: datetime = Field(...)
    updated_at: datetime = Field(...)


class DocumentListResponse(BaseModel):
    items: list[DocumentListItem] = Field(...)
    total: int = Field(...)
    limit: int = Field(...)
    offset: int = Field(...)
    # R12: matches the Page[T] envelope so clients have a single
    # "should I fetch the next page?" signal across all list endpoints.
    has_more: bool = Field(default=False)


class DocumentStatsResponse(BaseModel):
    total_files: int = Field(...)
    total_chunks: int = Field(...)
    storage_bytes: int = Field(...)
    last_indexed_at: datetime | None = Field(default=None)


class DocumentRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: str = Field(...)


class DocumentIngestResponse(BaseModel):
    job_id: str = Field(...)
    status: str = Field(...)
    progress_percent: int = Field(...)
    message: str | None = Field(default=None)
    collection_name: str | None = Field(default=None)


class DocumentUrlIngestResponse(BaseModel):
    document_id: str = Field(...)
    job_id: str = Field(...)
    status: str = Field(...)
    progress_percent: int = Field(...)
    file_name: str = Field(...)
    file_type: str = Field(...)
    file_size: int = Field(...)
    source_url: str | None = Field(default=None)


class DocumentIngestStatusResponse(BaseModel):
    job_id: str = Field(...)
    status: str = Field(...)
    progress_percent: int = Field(...)
    result: dict[str, Any] | None = Field(default=None)
    error: str | None = Field(default=None)
    created_at: datetime = Field(...)
    updated_at: datetime = Field(...)


class DocumentVersionListItem(BaseModel):
    id: str = Field(...)
    version_no: int = Field(...)
    is_active: bool = Field(...)
    validation_passed: bool = Field(...)
    lifecycle_stage: str = Field(...)
    promotion_status: str = Field(...)
    created_at: datetime = Field(...)
