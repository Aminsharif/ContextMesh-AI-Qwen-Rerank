from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LLMProviderBase(BaseModel):
    name: str
    type: str
    base_url: str | None = None
    api_key: str | None = None
    is_active: bool = True


class LLMProviderCreate(LLMProviderBase):
    # L1: extra='forbid' on the request body, NOT on Base. Base is shared
    # with LLMProviderPublic (response), where unknown ORM attrs would be a
    # spurious validation error rather than client misuse.
    model_config = ConfigDict(extra="forbid")


class LLMProviderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    type: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    is_active: bool | None = None


class LLMProviderValidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    api_key: str | None = None
    base_url: str | None = None


class LLMProviderPublic(LLMProviderBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime


class LLMModelBase(BaseModel):
    provider_id: str
    name: str
    model: str
    model_type: str
    context_size: int
    input_cost: float
    output_cost: float
    embedding_dimension: int | None = None
    is_active: bool = True


class LLMModelCreate(LLMModelBase):
    model_config = ConfigDict(extra="forbid")


class LLMModelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str | None = None
    name: str | None = None
    model: str | None = None
    model_type: str | None = None
    context_size: int | None = None
    input_cost: float | None = None
    output_cost: float | None = None
    embedding_dimension: int | None = None
    is_active: bool | None = None


class LLMModelValidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    model: str
    model_type: str


class LLMModelPublic(LLMModelBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime


class SettingBase(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    temperature: float
    max_tokens: int
    chunk_size: int
    chunk_overlap: int
    model_config_data: dict[str, Any] | None = Field(default=None, alias="model_config")


class SettingCreate(SettingBase):
    # Pydantic v2 merges model_config with the parent's, so populate_by_name
    # from SettingBase still applies — we're only ADDING extra='forbid' here.
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class SettingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    temperature: float | None = None
    max_tokens: int | None = None
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    model_config_data: dict[str, Any] | None = Field(default=None, alias="model_config")


class SettingPublic(SettingBase):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: str
    created_at: datetime
    updated_at: datetime
