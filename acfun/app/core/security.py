"""密码哈希（Argon2 + 线程池）、双 Token（JWT）签发校验与 MFA 种子加密。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

import jwt
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

from app.core.config import Settings
from app.core.exceptions import UnauthorizedError

_password_hasher = PasswordHash.recommended()
JWT_ALGORITHM = "HS256"


def _hash_sync(password: str) -> str:
    return _password_hasher.hash(password)


def _verify_sync(password: str, hashed: str) -> bool:
    return _password_hasher.verify(password, hashed)


async def hash_password(password: str) -> str:
    """将 CPU 密集的 Argon2 哈希丢入线程池执行，避免阻塞事件循环。"""
    return await asyncio.to_thread(_hash_sync, password)


async def verify_password(password: str, hashed: str) -> bool:
    """将 CPU 密集的 Argon2 校验丢入线程池执行。"""
    return await asyncio.to_thread(_verify_sync, password, hashed)


def create_token(
    user_id: int,
    token_type: Literal["access", "refresh"],
    settings: Settings,
) -> tuple[str, str, int]:
    """签发 JWT Token，返回 (token_str, jti, expires_in_seconds)。"""
    now = datetime.now(UTC)
    if token_type == "access":
        delta = timedelta(minutes=settings.access_token_expire_minutes)
    else:
        delta = timedelta(days=settings.refresh_token_expire_days)
    exp = now + delta
    jti = uuid4().hex
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": token_type,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=JWT_ALGORITHM)
    return token, jti, int(delta.total_seconds())


def decode_token(
    token: str,
    expected_type: Literal["access", "refresh"],
    settings: Settings,
) -> dict[str, Any]:
    """校验并解析 JWT Token，拒绝类型混用。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token 已过期") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("无效的 Token") from exc

    if payload.get("type") != expected_type:
        raise UnauthorizedError("Token 类型不匹配")
    sub = payload.get("sub")
    if not sub or not str(sub).isdigit():
        raise UnauthorizedError("Token 载荷缺少合法用户 ID")
    return payload


def _build_fernet(settings: Settings) -> Fernet:
    raw = settings.mfa_encryption_key.strip()
    if raw:
        key = raw.encode("utf-8")
    else:
        digest = hashlib.sha256(settings.jwt_secret_key.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plaintext: str, settings: Settings) -> str:
    """加密 MFA TOTP 种子后落库。"""
    return _build_fernet(settings).encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str, settings: Settings) -> str:
    """解密数据库中的 MFA TOTP 种子。"""
    try:
        return _build_fernet(settings).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise UnauthorizedError("MFA 密钥解密失败，请重新绑定") from exc
