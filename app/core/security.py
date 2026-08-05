import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

import jwt
from cryptography.fernet import Fernet
from passlib.context import CryptContext

from app.core.config import get_settings


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class TokenValidationError(Exception):
    pass


class TokenTypeError(TokenValidationError):
    pass


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def _get_signing_key(token_type: str) -> str:
    settings = get_settings()
    if token_type == "access":
        key = (settings.SECRET_KEY or settings.JWT_SECRET_KEY or "").strip()
    elif token_type == "refresh":
        key = (settings.REFRESH_SECRET_KEY or "").strip()
    else:
        raise TokenValidationError("Unsupported token type")
    if not key:
        raise TokenValidationError(
            f"Signing key is not configured for token type '{token_type}'. "
            "Set SECRET_KEY for access tokens and REFRESH_SECRET_KEY for refresh tokens."
        )
    return key


def create_access_token(subject: str, role: str) -> Dict[str, Any]:
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": subject,
        "role": role,
        "type": "access",
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return {
        "token": jwt.encode(payload, _get_signing_key("access"), algorithm=settings.JWT_ALGORITHM),
        "expires_at": expire,
    }


def create_refresh_token(subject: str, chain_iat: Optional[datetime] = None) -> Dict[str, Any]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    jti = str(uuid4())
    # R9: chain_iat is the issued-at timestamp of the FIRST token in this
    # refresh chain. Fresh login -> caller passes None and we stamp `now`.
    # Refresh -> caller threads the prior chain_iat through so every
    # descendant carries the absolute deadline. Defense-in-depth duplicate
    # of the DB column on `refresh_tokens.chain_iat`; we trust the row, but
    # the JWT claim lets the verifier reason about the chain offline.
    if chain_iat is None:
        chain_iat = now
    elif chain_iat.tzinfo is None or chain_iat.tzinfo.utcoffset(chain_iat) is None:
        chain_iat = chain_iat.replace(tzinfo=timezone.utc)
    payload = {
        "sub": subject,
        "type": "refresh",
        "jti": jti,
        "exp": expire,
        "iat": now,
        "chain_iat": int(chain_iat.timestamp()),
    }
    return {
        "token": jwt.encode(payload, _get_signing_key("refresh"), algorithm=settings.JWT_ALGORITHM),
        "jti": jti,
        "expires_at": expire,
        "chain_iat": chain_iat,
    }


def decode_token(token: str, token_type: str) -> Dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            _get_signing_key(token_type),
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["exp", "sub", "type"]},
        )
    except jwt.InvalidTokenError as exc:
        raise TokenValidationError("Invalid or expired token") from exc
    if payload.get("type") != token_type:
        raise TokenTypeError(f"Expected token type '{token_type}'")
    return payload


def generate_plain_token() -> str:
    return uuid4().hex


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_hashed_token(token: str, token_hash: Optional[str]) -> bool:
    if not token_hash:
        return False
    return hash_token(token) == token_hash


def encrypt_api_key(api_key: str) -> str:
    """Encrypt API key using Fernet symmetric encryption"""
    settings = get_settings()
    fernet = Fernet(settings.API_KEY_ENCRYPTION_KEY.encode())
    encrypted_key = fernet.encrypt(api_key.encode())
    return encrypted_key.decode()


def decrypt_api_key(encrypted_api_key: str) -> str:
    """Decrypt API key using Fernet symmetric encryption"""
    settings = get_settings()
    fernet = Fernet(settings.API_KEY_ENCRYPTION_KEY.encode())
    decrypted_key = fernet.decrypt(encrypted_api_key.encode())
    return decrypted_key.decode()
