from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# L1: lock down request bodies. extra='forbid' rejects unknown fields with
# a 422 instead of silently ignoring them — catches typos at the boundary
# (e.g. {"emial": ...}) and prevents drift if the client schema evolves
# unilaterally. Response models stay open since the client can ignore extras.
_STRICT = ConfigDict(extra="forbid")


class RegisterRequest(BaseModel):
    model_config = _STRICT

    email: EmailStr
    username: Optional[str] = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=128)
    full_name: Optional[str] = Field(default=None, max_length=120)


class LoginRequest(BaseModel):
    model_config = _STRICT

    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    model_config = _STRICT

    refresh_token: str


class LogoutRequest(BaseModel):
    model_config = _STRICT

    refresh_token: str


class TokenPayload(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str
    access_expires_at: datetime
    refresh_expires_at: datetime


class PasswordResetRequest(BaseModel):
    model_config = _STRICT

    email: EmailStr


class PasswordResetConfirm(BaseModel):
    model_config = _STRICT

    token: str
    new_password: str = Field(min_length=8, max_length=128)


class EmailVerificationResponse(BaseModel):
    verified: bool
