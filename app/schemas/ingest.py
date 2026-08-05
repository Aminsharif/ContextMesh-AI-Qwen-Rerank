from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, HttpUrl, Field

from app.ingest.config import IndexingStrategy

_STRICT = ConfigDict(extra="forbid")


class FileIngestRequest(BaseModel):
    model_config = _STRICT

    files: Optional[List[str]] = None
    directory: Optional[str] = None
    user_id: Optional[str] = None
    namespace: Optional[str] = None


class WebsiteIngestRequest(BaseModel):
    model_config = _STRICT

    url: HttpUrl
    name: str = Field(min_length=1, max_length=120)
    index_name: str = Field(min_length=1, max_length=120)
    user_id: Optional[str] = None
    strategy: IndexingStrategy = IndexingStrategy.SITEMAP
    filter_urls: Optional[List[str]] = None
    allowed_domains: Optional[List[str]] = None
    exclude_patterns: Optional[List[str]] = None
    max_depth: Optional[int] = 2
    chunk_size: int = 500
    chunk_overlap: int = 100


class IngestionRequest(BaseModel):
    model_config = _STRICT

    url: HttpUrl
    user_id: Optional[str] = None
    name: Optional[str] = None
    index_name: Optional[str] = None
    strategy: IndexingStrategy = IndexingStrategy.SITEMAP
    filter_urls: Optional[List[str]] = None
    allowed_domains: Optional[List[str]] = None
    exclude_patterns: Optional[List[str]] = None
    max_depth: Optional[int] = 2
    chunk_size: Optional[int] = 4000
    chunk_overlap: Optional[int] = 200
    force_update: Optional[bool] = False


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class BatchIngestionRequest(BaseModel):
    model_config = _STRICT

    file_paths: List[str] = Field(..., description="List of file paths to ingest")
    user_id: Optional[str] = Field(None, description="User ID for document isolation")
    namespace: Optional[str] = Field(None, description="Namespace for multi-tenancy")


class UserIngestionRequest(BaseModel):
    model_config = _STRICT

    user_id: str = Field(..., description="User ID for document isolation")
    namespace: Optional[str] = Field(None, description="Namespace for multi-tenancy")
