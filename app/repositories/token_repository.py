import logging

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.refresh_token import RefreshToken


class TokenRepository:
    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def create(self, token: RefreshToken) -> RefreshToken:
        self.db.add(token)
        self.db.commit()
        self.db.refresh(token)
        self.logger.info("repo.token.create jti=%s user_id=%s", token.token_jti, token.user_id)
        return token

    def get_by_jti(self, jti: str) -> RefreshToken | None:
        self.logger.debug("repo.token.get_by_jti jti=%s", jti)
        return self.db.execute(
            select(RefreshToken).where(RefreshToken.token_jti == jti)
        ).scalar_one_or_none()

    def revoke(self, token: RefreshToken) -> RefreshToken:
        token.revoked = True
        self.db.add(token)
        self.db.commit()
        self.db.refresh(token)
        self.logger.info("repo.token.revoke jti=%s user_id=%s", token.token_jti, token.user_id)
        return token

    def delete_by_user_id(self, user_id: str) -> int:
        result = self.db.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
        self.db.commit()
        deleted = result.rowcount or 0
        self.logger.info("repo.token.delete user_id=%s deleted=%s", user_id, deleted)
        return deleted
