import logging

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models.document_acl import DocumentAcl


class DocumentAclRepository:
    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def list_effective_for_user(self, tenant_id: str, user_id: str) -> list[DocumentAcl]:
        self.logger.debug("repo.document_acl.list_effective tenant_id=%s user_id=%s", tenant_id, user_id)
        rows = self.db.execute(
            select(DocumentAcl).where(
                and_(
                    DocumentAcl.tenant_id == tenant_id,
                    DocumentAcl.is_active.is_(True),
                    DocumentAcl.effect == "allow",
                    (
                        ((DocumentAcl.principal_type == "user") & (DocumentAcl.principal_id == user_id))
                        | ((DocumentAcl.principal_type == "tenant") & (DocumentAcl.principal_id == tenant_id))
                    ),
                )
            )
        ).scalars().all()
        return list(rows)
