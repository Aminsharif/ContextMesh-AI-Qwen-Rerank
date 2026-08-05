import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_version import DocumentVersion
from app.schemas.common import PAGE_LIMIT_MAX
from app.utils.validators import safe_search_pattern


class IngestRepository:
    """Persistence boundary for the `documents` table.

    All callers go through this class — service layer, worker, ingest API.
    Each mutating method commits before returning so the caller can rely
    on visibility from a fresh session immediately after. Reads are NOT
    tenant-scoped here (callers above this layer enforce ownership); the
    one place where tenancy bleeds through is `list_documents` which
    requires `user_id`.
    """

    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def create(self, document: Document) -> Document:
        """Insert and commit a new Document row, returning the refreshed
        instance with DB-generated fields populated.
        """
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)
        self.logger.info("repo.document.create document_id=%s user_id=%s", document.id, document.user_id)
        return document

    def get_by_id(self, document_id: str) -> Optional[Document]:
        """Fetch a single Document by primary key. Returns None when not
        found — does NOT raise.
        """
        self.logger.debug("repo.document.get_by_id document_id=%s", document_id)
        return self.db.execute(select(Document).where(Document.id == document_id)).scalar_one_or_none()

    def update(self, document: Document) -> Document:
        """Touch `updated_at` and persist the (possibly mutated) instance.
        Idempotent — calling on a row with no field changes still bumps
        `updated_at` (intentional: it serves as a "last-touched" signal).
        """
        document.updated_at = datetime.utcnow()
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)
        self.logger.info("repo.document.update document_id=%s status=%s", document.id, document.status)
        return document

    def delete(self, document: Document) -> None:
        """Hard-delete the row. Caller is responsible for cascading work
        (vector store, parent/child rows) BEFORE calling this — once we
        commit, there's no way to recover the row's identity.
        """
        self.db.delete(document)
        self.db.commit()
        self.logger.info("repo.document.delete document_id=%s user_id=%s", document.id, document.user_id)

    def list_documents(
        self,
        user_id: str,
        search: Optional[str],
        status: Optional[str],
        limit: int,
        offset: int,
        sort: str,
        order: str,
    ) -> tuple[list[Document], int]:
        """Paginated, owner-scoped document listing for the user dashboard.

        Filters out soft-deleted versions and rows on legal hold so the
        dashboard never surfaces them. Returns `(items, total)` where
        `total` is the unpaginated count of matches — clients use it to
        compute `has_more` and total-page counts.

        Args:
            user_id: Owner filter; never optional. We deliberately don't
                accept `None` here because a route bug should fail loud
                rather than silently leak rows across users.
            search: ILIKE pattern on `file_name`. Sanitized via
                `safe_search_pattern` to defang `%`/`_` wildcards.
            status: Exact match on `Document.status`. Common values:
                `"queued"`, `"indexing"`, `"ready"`, `"failed"`.
            limit / offset: Pagination. Both are clamped defensively
                (`PAGE_LIMIT_MAX`) so an internal caller passing
                nonsense can't OOM the worker.
            sort: One of `"created_at"` (default) or `"updated_at"`.
            order: `"desc"` (default) or `"asc"`.
        """
        query = (
            select(Document)
            .join(
                DocumentVersion,
                (DocumentVersion.document_id == Document.id) & (DocumentVersion.is_active.is_(True)),
                isouter=True,
            )
            .where(Document.user_id == user_id)
            .where(
                (DocumentVersion.id.is_(None))
                | ((DocumentVersion.soft_deleted.is_(False)) & (DocumentVersion.legal_hold.is_(False)))
            )
        )
        search_pattern = safe_search_pattern(search)
        if search_pattern:
            query = query.where(Document.file_name.ilike(f"%{search_pattern}%", escape="\\"))
        if status:
            query = query.where(Document.status == status)

        sort_column = Document.created_at if sort == "created_at" else Document.updated_at
        order_by = desc(sort_column) if order == "desc" else asc(sort_column)

        count_query = select(func.count()).select_from(query.subquery())
        total = self.db.execute(count_query).scalar_one()

        # R12: defense-in-depth clamp. Routers already validate via Query(le=...)
        # but internal callers (services, jobs) can pass anything; refusing
        # nonsense here means a single-line bug can't crash the worker by
        # asking for a million rows.
        safe_limit = max(1, min(int(limit or 1), PAGE_LIMIT_MAX))
        safe_offset = max(0, int(offset or 0))

        items = list(
            self.db.execute(query.order_by(order_by).limit(safe_limit).offset(safe_offset)).scalars().all()
        )
        return items, total

    def list_by_user_id(self, user_id: str) -> list[Document]:
        """Return every promoted, non-deleted, non-legal-hold document for
        a user. Used for cascading deletes (when a user is removed) and
        for tenant-export workflows. Skips drafts intentionally — a
        half-indexed document shouldn't surface in a delete cascade.
        """
        return list(
            self.db.execute(
                select(Document)
                .join(
                    DocumentVersion,
                    (DocumentVersion.document_id == Document.id) & (DocumentVersion.is_active.is_(True)),
                    isouter=True,
                )
                .where(Document.user_id == user_id)
                .where(
                    (DocumentVersion.id.is_(None))
                    | (
                        (DocumentVersion.lifecycle_stage == "promoted")
                        & (DocumentVersion.promotion_status == "promoted")
                        & (DocumentVersion.validation_passed.is_(True))
                        & (DocumentVersion.soft_deleted.is_(False))
                        & (DocumentVersion.legal_hold.is_(False))
                    )
                )
            ).scalars().all()
        )
