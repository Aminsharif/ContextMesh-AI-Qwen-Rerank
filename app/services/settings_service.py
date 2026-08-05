import logging

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.settings import Setting
from app.repositories.settings_repository import SettingsRepository


class SettingsService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = SettingsRepository(db)
        self.logger = logging.getLogger(__name__)

    def get_setting(self, setting_id: str) -> Setting:
        self.logger.info("settings.get setting_id=%s", setting_id)
        setting = self.repo.get_by_id(setting_id)
        if not setting:
            raise AppException("Setting not found", 404, "setting_not_found")
        return setting

    def list_settings(self, limit: int, offset: int) -> tuple[list[Setting], int]:
        self.logger.info("settings.list")
        return self.repo.list(limit, offset)

    def create_setting(
        self,
        temperature: float,
        max_tokens: int,
        chunk_size: int,
        chunk_overlap: int,
        model_config_data: dict | None,
    ) -> Setting:
        self.logger.info("settings.create")
        setting = Setting(
            temperature=temperature,
            max_tokens=max_tokens,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            model_config=model_config_data,
        )
        return self.repo.create(setting)

    def update_setting(
        self,
        setting_id: str,
        temperature: float | None,
        max_tokens: int | None,
        chunk_size: int | None,
        chunk_overlap: int | None,
        model_config_data: dict | None,
    ) -> Setting:
        setting = self.get_setting(setting_id)
        if temperature is not None:
            setting.temperature = temperature
        if max_tokens is not None:
            setting.max_tokens = max_tokens
        if chunk_size is not None:
            setting.chunk_size = chunk_size
        if chunk_overlap is not None:
            setting.chunk_overlap = chunk_overlap
        if model_config_data is not None:
            setting.model_config = model_config_data
        self.logger.info("settings.update setting_id=%s", setting_id)
        return self.repo.update(setting)

    def delete_setting(self, setting_id: str) -> None:
        setting = self.get_setting(setting_id)
        self.logger.info("settings.delete setting_id=%s", setting_id)
        self.repo.delete(setting)
