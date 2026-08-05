import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import select, func, or_, desc
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.common import PAGE_LIMIT_MAX
from app.utils.validators import safe_search_pattern


class UserRepository:
    """Persistence boundary for the `users` table.

    Lookups by email/username are case-sensitive at the DB level — call
    sites normalize before reaching this layer. The lookups all return
    `None` on miss rather than raising; the service layer converts to a
    404 when appropriate.
    """

    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def get_by_email(self, email: str) -> Optional[User]:
        """Lookup by exact email. Returns None on miss (callers raise)."""
        self.logger.debug("repo.user.get_by_email email=%s", email)
        return self.db.execute(select(User).where(User.email == email)).scalar_one_or_none()

    def get_by_username(self, username: str) -> Optional[User]:
        """Lookup by exact username. Returns None on miss."""
        self.logger.debug("repo.user.get_by_username username=%s", username)
        return self.db.execute(select(User).where(User.username == username)).scalar_one_or_none()

    def get_by_id(self, user_id: str) -> Optional[User]:
        """Lookup by primary key. Returns None on miss."""
        self.logger.debug("repo.user.get_by_id user_id=%s", user_id)
        return self.db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()

    def create(self, user: User) -> User:
        """Insert a new user row and commit. Caller must ensure
        uniqueness on email/username — this method assumes the service
        layer already checked.
        """
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        self.logger.info("repo.user.create user_id=%s", user.id)
        return user

    def update(self, user: User) -> User:
        """Bump `updated_at` and persist mutated fields. Idempotent."""
        user.updated_at = datetime.utcnow()
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        self.logger.info("repo.user.update user_id=%s", user.id)
        return user

    def delete(self, user: User) -> None:
        """Hard-delete the user. Cascading cleanup of refresh tokens,
        documents, etc. happens in `UserService.delete_user` BEFORE this
        is called — calling without that prep leaves orphans.
        """
        self.db.delete(user)
        self.db.commit()
        self.logger.info("repo.user.delete user_id=%s", user.id)

    def list_users(
        self,
        search: Optional[str],
        role: Optional[str],
        is_active: Optional[bool],
        limit: int,
        offset: int,
    ) -> tuple[list[User], int]:
        """Paginated user listing for the admin console.

        Returns `(items, total)`. `total` is computed BEFORE pagination
        so the admin UI can show "Showing 20 of 137". Search runs across
        email, full_name, and username with `ILIKE` — pattern is sanitized
        upstream via `safe_search_pattern` to neutralize `%`/`_`.

        Args:
            search: Optional ILIKE pattern matched against email,
                full_name, and username. Empty/None disables the filter.
            role: Exact-match role filter (e.g. "user", "admin").
            is_active: Three-valued — None means "include both",
                True/False filters to that subset.
            limit / offset: Bounded by `PAGE_LIMIT_MAX` defensively.
        """
        query = select(User)
        search_pattern = safe_search_pattern(search)
        if search_pattern:
            query = query.where(
                or_(
                    User.email.ilike(f"%{search_pattern}%", escape="\\"),
                    User.full_name.ilike(f"%{search_pattern}%", escape="\\"),
                    User.username.ilike(f"%{search_pattern}%", escape="\\"),
                )
            )
        if role:
            query = query.where(User.role == role)
        if is_active is not None:
            query = query.where(User.is_active == is_active)

        count_query = select(func.count()).select_from(query.subquery())
        total = self.db.execute(count_query).scalar_one()

        # R12: defense-in-depth clamp; see ingest_repository.list_documents.
        safe_limit = max(1, min(int(limit or 1), PAGE_LIMIT_MAX))
        safe_offset = max(0, int(offset or 0))

        items = list(
            self.db.execute(
                query.order_by(desc(User.created_at)).limit(safe_limit).offset(safe_offset)
            )
            .scalars()
            .all()
        )
        self.logger.info("repo.user.list count=%s", total)
        return items, total
