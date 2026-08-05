import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.orm import Session

from app.models.indexing_job import IndexingJob


class IndexingJobRepository:
    """Persistence boundary for `indexing_jobs`.

    Handles the lease + heartbeat machinery that lets multiple workers
    coordinate without stepping on each other. The lease columns
    (`lease_owner`, `lease_expires_at`) are the authoritative source of
    truth for "is this job currently being worked"; an expired lease is
    fair game for another worker to claim.
    """

    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def create(self, job: IndexingJob) -> IndexingJob:
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)
        self.logger.info("repo.indexing_job.create job_id=%s document_id=%s", job.id, job.document_id)
        return job

    def get_by_id(self, job_id: str) -> Optional[IndexingJob]:
        self.logger.debug("repo.indexing_job.get_by_id job_id=%s", job_id)
        return self.db.execute(select(IndexingJob).where(IndexingJob.id == job_id)).scalar_one_or_none()

    def update(self, job: IndexingJob) -> IndexingJob:
        self.db.add(job)
        self.db.commit()
        self.logger.info("repo.indexing_job.update job_id=%s status=%s", job.id, job.status)
        return job

    def increment_attempts(self, job: IndexingJob) -> IndexingJob:
        job.attempts = (job.attempts or 0) + 1
        self.db.add(job)
        self.db.commit()
        self.logger.info("repo.indexing_job.attempt job_id=%s attempts=%s", job.id, job.attempts)
        return job

    def mark_started(self, job: IndexingJob) -> IndexingJob:
        job.started_at = datetime.utcnow()
        if not job.heartbeat_at:
            job.heartbeat_at = job.started_at
        self.db.add(job)
        self.db.commit()
        return job

    def mark_completed(self, job: IndexingJob) -> IndexingJob:
        job.completed_at = datetime.utcnow()
        job.lease_owner = None
        job.lease_expires_at = None
        self.db.add(job)
        self.db.commit()
        return job

    def claim_lease(self, job: IndexingJob, lease_owner: str, lease_seconds: int) -> bool:
        """Attempt to claim an exclusive lease on a job for `lease_owner`.

        Returns True if the calling worker now owns the lease, False if
        another worker holds it. The claim uses a compare-and-swap on
        `(lease_owner, lease_expires_at)` so two workers racing to claim
        the same job both see consistent results — exactly one wins, the
        other gets False without overwriting state.

        A worker that already owns the lease can re-claim (extending its
        expiry) — that's how a long stage holds the lease across
        heartbeats. The minimum lease is clamped to 30 seconds; shorter
        leases would cause healthy workers to lose ownership during normal
        DB hiccups.
        """
        now = datetime.utcnow()
        expires_at = datetime.utcfromtimestamp(now.timestamp() + max(30, int(lease_seconds)))
        current = (
            self.db.execute(
                select(IndexingJob.lease_owner, IndexingJob.lease_expires_at).where(IndexingJob.id == job.id)
            )
            .first()
        )
        if current is None:
            return False
        current_owner = str(current[0]) if current[0] is not None else None
        current_expires_at = current[1]
        if current_owner is not None and current_owner != str(lease_owner):
            return False
        stmt = update(IndexingJob).where(IndexingJob.id == job.id)
        if current_owner is None:
            stmt = stmt.where(IndexingJob.lease_owner.is_(None))
        else:
            stmt = stmt.where(IndexingJob.lease_owner == current_owner)
        if current_expires_at is None:
            stmt = stmt.where(IndexingJob.lease_expires_at.is_(None))
        else:
            stmt = stmt.where(IndexingJob.lease_expires_at == current_expires_at)
        result = self.db.execute(
            stmt.values(
                lease_owner=str(lease_owner),
                lease_expires_at=expires_at,
                heartbeat_at=now,
            )
        )
        self.db.commit()
        claimed = int(result.rowcount or 0) == 1
        if claimed:
            job.lease_owner = str(lease_owner)
            job.lease_expires_at = expires_at
            job.heartbeat_at = now
        return claimed

    def heartbeat(self, job: IndexingJob, lease_owner: str, lease_seconds: int) -> bool:
        """Bump the lease deadline AND `heartbeat_at` to prove the worker
        is still alive. Returns False if the caller no longer owns the
        lease (someone else stole it after expiry) — the worker should
        treat False as "stop, you've been preempted" and abandon the job.
        """
        now = datetime.utcnow()
        expires_at = datetime.utcfromtimestamp(now.timestamp() + max(30, int(lease_seconds)))
        result = self.db.execute(
            update(IndexingJob)
            .where(IndexingJob.id == job.id)
            .where(IndexingJob.lease_owner == str(lease_owner))
            .values(
                heartbeat_at=now,
                lease_expires_at=expires_at,
            )
        )
        self.db.commit()
        ok = int(result.rowcount or 0) == 1
        if ok:
            job.heartbeat_at = now
            job.lease_expires_at = expires_at
        return ok

    def set_stage(self, job: IndexingJob, stage: str, commit: bool = True) -> IndexingJob:
        job.current_stage = stage
        self.db.add(job)
        if commit:
            self.db.commit()
        return job

    def update_stage_and_heartbeat(
        self,
        job: IndexingJob,
        stage: str,
        lease_owner: str,
        lease_seconds: int,
    ) -> bool:
        now = datetime.utcnow()
        expires_at = datetime.utcfromtimestamp(now.timestamp() + max(30, int(lease_seconds)))
        result = self.db.execute(
            update(IndexingJob)
            .where(IndexingJob.id == job.id)
            .where(IndexingJob.lease_owner == str(lease_owner))
            .values(
                current_stage=str(stage),
                heartbeat_at=now,
                lease_expires_at=expires_at,
            )
        )
        self.db.commit()
        ok = int(result.rowcount or 0) == 1
        if ok:
            job.current_stage = str(stage)
            job.heartbeat_at = now
            job.lease_expires_at = expires_at
        return ok

    def get_active_by_document_id(self, document_id: str) -> Optional[IndexingJob]:
        self.logger.debug("repo.indexing_job.get_active document_id=%s", document_id)
        return (
            self.db.execute(
                select(IndexingJob)
                .where(IndexingJob.document_id == document_id)
                .where(IndexingJob.status.in_(["pending", "running"]))
                .order_by(IndexingJob.created_at.desc())
            )
            .scalars()
            .first()
        )

    def get_active_by_idempotency_key(self, tenant_id: str, idempotency_key: str) -> Optional[IndexingJob]:
        return (
            self.db.execute(
                select(IndexingJob)
                .where(IndexingJob.tenant_id == tenant_id)
                .where(IndexingJob.idempotency_key == idempotency_key)
                .where(IndexingJob.status.in_(["pending", "running"]))
                .order_by(IndexingJob.created_at.desc())
            )
            .scalars()
            .first()
        )

    def delete_by_document_id(self, document_id: str) -> int:
        result = self.db.execute(delete(IndexingJob).where(IndexingJob.document_id == document_id))
        self.db.commit()
        deleted = result.rowcount or 0
        self.logger.info("repo.indexing_job.delete document_id=%s deleted=%s", document_id, deleted)
        return deleted
