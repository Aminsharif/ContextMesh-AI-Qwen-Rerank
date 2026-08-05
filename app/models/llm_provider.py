import logging
from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, String, Text

from app.core.database import Base
from app.core.security import decrypt_api_key, encrypt_api_key

logger = logging.getLogger(__name__)


class LLMProvider(Base):
    __tablename__ = "llm_providers"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name = Column(String(255), nullable=False, index=True)
    type = Column(String(50), nullable=False)
    base_url = Column(String(512), nullable=True)
    api_key = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def set_api_key(self, api_key: str | None) -> None:
        """Encrypt and store the API key in the existing api_key column"""
        if api_key:
            self.api_key = encrypt_api_key(api_key)
        else:
            self.api_key = None

    def get_api_key(self) -> str | None:
        """Decrypt and return the API key from the api_key column"""
        if self.api_key:
            try:
                return decrypt_api_key(self.api_key)
            except Exception:
                logger.warning("llm_provider.decrypt_api_key_failed provider_id=%s", self.id)
                return self.api_key
        return None
