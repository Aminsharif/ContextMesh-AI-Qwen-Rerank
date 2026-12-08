import logging
from datetime import datetime
from typing import Iterable

from sqlalchemy import and_, desc, func, select
from sqlalchemy.orm import Session

from app.models.retrieval_log import RetrievalLog
from app.models.retrieval_log_hit import RetrievalLogHit


class RetrievalLogRepository:
    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def create_log(self, log_entry: RetrievalLog) -> RetrievalLog:
        self.db.add(log_entry)
        self.db.flush()
        self.logger.info("repo.retrieval_log.create log_id=%s user_id=%s", log_entry.id, log_entry.user_id)
        return log_entry

    def create_hits(self, hits: Iterable[RetrievalLogHit]) -> int:
        payload = list(hits)
        if not payload:
            return 0
        self.db.add_all(payload)
        self.logger.info("repo.retrieval_log.hits.create count=%s", len(payload))
        return len(payload)

    def list_logs(
        self,
        tenant_id: str | None,
        user_id: str | None,
        request_id: str | None,
        thread_id: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
        limit: int,
        offset: int,
    ) -> tuple[list[RetrievalLog], int]:
        predicates = []
        if tenant_id:
            predicates.append(RetrievalLog.tenant_id == tenant_id)
        if user_id:
            predicates.append(RetrievalLog.user_id == user_id)
        if request_id:
            predicates.append(RetrievalLog.run_id == request_id)
        if thread_id:
            predicates.append(RetrievalLog.thread_id == thread_id)
        if date_from:
            predicates.append(RetrievalLog.created_at >= date_from)
        if date_to:
            predicates.append(RetrievalLog.created_at <= date_to)
        base_query = select(RetrievalLog)
        if predicates:
            base_query = base_query.where(and_(*predicates))
        total = int(
            self.db.execute(
                select(func.count()).select_from(base_query.subquery())
            ).scalar_one()
        )
        rows = (
            self.db.execute(
                base_query.order_by(desc(RetrievalLog.created_at), desc(RetrievalLog.id)).limit(limit).offset(offset)
            )
            .scalars()
            .all()
        )
        return list(rows), total

    def list_hits(self, retrieval_log_id: str) -> list[RetrievalLogHit]:
        rows = (
            self.db.execute(
                select(RetrievalLogHit)
                .where(RetrievalLogHit.retrieval_log_id == retrieval_log_id)
                .order_by(RetrievalLogHit.hit_stage, RetrievalLogHit.rank_position)
            )
            .scalars()
            .all()
        )
        return list(rows)
