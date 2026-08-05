from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr
    username: Optional[str]
    full_name: Optional[str]
    profile_image: Optional[str]
    role: str
    email_verified: bool
    created_at: datetime
    updated_at: datetime


class UserMe(UserBase):
    is_active: bool


class UserPublic(UserBase):
    is_active: bool


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(default=None, max_length=120)
    profile_image: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)


class UserPasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UserStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class AdminPasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=8, max_length=128)
