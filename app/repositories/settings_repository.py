import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models.settings import Setting


class SettingsRepository:
    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def get_by_id(self, setting_id: str) -> Optional[Setting]:
        self.logger.debug("repo.settings.get_by_id setting_id=%s", setting_id)
        return self.db.execute(
            select(Setting).where(Setting.id == setting_id)
        ).scalar_one_or_none()

    def create(self, setting: Setting) -> Setting:
        self.db.add(setting)
        self.db.commit()
        self.db.refresh(setting)
        self.logger.info("repo.settings.create setting_id=%s", setting.id)
        return setting

    def update(self, setting: Setting) -> Setting:
        setting.updated_at = datetime.utcnow()
        self.db.add(setting)
        self.db.commit()
        self.db.refresh(setting)
        self.logger.info("repo.settings.update setting_id=%s", setting.id)
        return setting

    def delete(self, setting: Setting) -> None:
        self.db.delete(setting)
        self.db.commit()
        self.logger.info("repo.settings.delete setting_id=%s", setting.id)

    def list(self, limit: int, offset: int) -> tuple[list[Setting], int]:
        query = select(Setting)
        count_query = select(func.count()).select_from(query.subquery())
        total = self.db.execute(count_query).scalar_one()

        items = list(
            self.db.execute(query.order_by(desc(Setting.created_at)).limit(limit).offset(offset))
            .scalars()
            .all()
        )
        self.logger.info("repo.settings.list count=%s", total)
        return items, total
