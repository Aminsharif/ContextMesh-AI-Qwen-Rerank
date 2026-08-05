from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, HttpUrl


class IndexingStrategy(str, Enum):
    SITEMAP = "sitemap"
    RECURSIVE = "recursive"
    CUSTOM = "custom"


class WebsiteConfig(BaseModel):
    url: HttpUrl
    name: str
    index_name: str
    user_id: str
    strategy: IndexingStrategy = IndexingStrategy.SITEMAP
    filter_urls: Optional[List[str]] = None
    allowed_domains: Optional[List[str]] = None
    exclude_patterns: Optional[List[str]] = None
    max_depth: Optional[int] = 2
    chunk_size: int = 500
    chunk_overlap: int = 100
