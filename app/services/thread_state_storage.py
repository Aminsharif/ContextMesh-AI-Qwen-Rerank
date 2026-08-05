from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.thread import Thread
from app.models.thread_state_manifest import ThreadStateManifest


logger = logging.getLogger(__name__)


def _manifest_uri(thread_id: str) -> str:
    return f"db://thread-manifests/{str(thread_id)}"


def _retention_days() -> int:
    settings = get_settings()
    return max(1, int(getattr(settings, "THREAD_STATE_MANIFEST_RETENTION_DAYS", 30) or 30))


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=_retention_days())


def load_manifest_by_thread_id(thread_id: str, db: Session | None = None) -> dict[str, Any]:
    own_session = db is None
    session = db or SessionLocal()
    try:
        try:
            row = session.get(ThreadStateManifest, str(thread_id))
        except Exception:
            logger.warning("thread_manifest.load_failed thread_id=%s", thread_id, exc_info=True)
            return {}
        if row is None:
            return {}
        payload = row.payload_json if isinstance(row.payload_json, dict) else {}
        return payload
    finally:
        if own_session:
            session.close()


def load_manifest_by_uri(manifest_uri: str | None, db: Session | None = None) -> dict[str, Any]:
    uri = str(manifest_uri or "").strip()
    if not uri.startswith("db://thread-manifests/"):
        return {}
    thread_id = uri.rsplit("/", 1)[-1]
    if not thread_id:
        return {}
    return load_manifest_by_thread_id(thread_id=thread_id, db=db)


def save_manifest(thread_id: str, payload: dict[str, Any], db: Session | None = None) -> str:
    own_session = db is None
    session = db or SessionLocal()
    try:
        manifest_uri = _manifest_uri(thread_id)
        row = session.get(ThreadStateManifest, str(thread_id))
        if row is None:
            row = ThreadStateManifest(thread_id=str(thread_id), manifest_uri=manifest_uri)
        row.payload_json = json.loads(json.dumps(payload if isinstance(payload, dict) else {}, default=str))
        row.expires_at = _expires_at()
        row.manifest_uri = manifest_uri
        session.add(row)
        if own_session:
            session.commit()
        return manifest_uri
    finally:
        if own_session:
            session.close()


def delete_manifest(thread_id: str | None = None, manifest_uri: str | None = None, db: Session | None = None) -> int:
    tid = str(thread_id or "").strip()
    uri = str(manifest_uri or "").strip()
    if not tid and uri.startswith("db://thread-manifests/"):
        tid = uri.rsplit("/", 1)[-1]
    if not tid:
        return 0
    own_session = db is None
    session = db or SessionLocal()
    try:
        deleted = session.execute(delete(ThreadStateManifest).where(ThreadStateManifest.thread_id == tid))
        if own_session:
            session.commit()
        return int(getattr(deleted, "rowcount", 0) or 0)
    finally:
        if own_session:
            session.close()


def run_retention_cleanup(owner_id: str | None = None, db: Session | None = None) -> dict[str, int]:
    own_session = db is None
    session = db or SessionLocal()
    now = datetime.now(timezone.utc)
    try:
        expired_rows = (
            session.execute(
                select(ThreadStateManifest).where(ThreadStateManifest.expires_at.is_not(None), ThreadStateManifest.expires_at < now)
            )
            .scalars()
            .all()
        )
        removed = 0
        for row in expired_rows:
            if owner_id:
                thread = session.get(Thread, row.thread_id)
                if thread is None or str(thread.owner_id or "") != str(owner_id):
                    continue
            session.delete(row)
            removed += 1
        if removed > 0:
            session.flush()
            q = select(Thread).where(Thread.state_manifest_uri.like("db://thread-manifests/%"))
            if owner_id:
                q = q.where(Thread.owner_id == str(owner_id))
            threads = session.execute(q).scalars().all()
            for thread in threads:
                manifest = load_manifest_by_uri(thread.state_manifest_uri, db=session)
                if not manifest:
                    thread.state_manifest_uri = None
                    session.add(thread)
        if own_session:
            session.commit()
        return {"removed_manifests": int(removed)}
    finally:
        if own_session:
            session.close()
