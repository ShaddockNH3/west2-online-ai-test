"""用户认证、双 Token 轮换（含 jti 黑名单防重放）、MFA（TOTP）与头像上传服务。"""

from __future__ import annotations

import base64
import io
from collections.abc import AsyncIterator

import pyotp
import qrcode
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.storage_client import StorageClient
from app.core.config import Settings
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.id_gen import generate_id
from app.core.logging import get_logger
from app.core.security import (
    create_token,
    decode_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.repositories.user_repo import UserRepository
from app.services.common import (
    ALLOWED_IMAGE_EXTS,
    REFRESH_BLACKLIST_PREFIX,
    validate_extension,
)

logger = get_logger("auth_service")


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        redis: Redis | None = None,
        storage: StorageClient | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.redis = redis
        self.storage = storage
        self.user_repo = UserRepository(session)

    async def register(self, username: str, password: str) -> User:
        username = username.strip()
        if not 3 <= len(username) <= 32:
            raise BadRequestError("用户名长度需在 3~32 个字符之间")
        if not 6 <= len(password) <= 72:
            raise BadRequestError("密码长度需在 6~72 个字符之间")

        existing = await self.user_repo.get_by_username(username)
        if existing is not None:
            raise ConflictError("用户名已存在")

        pwd_hash = await hash_password(password)
        user = User(id=generate_id(), username=username, password_hash=pwd_hash)
        try:
            await self.user_repo.create(user)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        logger.info("user_registered", user_id=str(user.id), username=username)
        return user

    async def login(
        self, username: str, password: str, totp_code: str | None = None
    ) -> tuple[User, str, str, int]:
        user = await self.user_repo.get_by_username(username.strip())
        if user is None or not await verify_password(password, user.password_hash):
            raise UnauthorizedError("用户名或密码错误")

        if user.mfa_enabled:
            if not totp_code or not user.mfa_secret_enc:
                raise UnauthorizedError("当前账号已启用 MFA，请提供 6 位验证码")
            secret = decrypt_secret(user.mfa_secret_enc, self.settings)
            if not pyotp.TOTP(secret).verify(totp_code.strip(), valid_window=1):
                raise UnauthorizedError("MFA 验证码无效")

        access_token, _, expires_in = create_token(user.id, "access", self.settings)
        refresh_token, _, _ = create_token(user.id, "refresh", self.settings)
        logger.info("user_logged_in", user_id=str(user.id))
        return user, access_token, refresh_token, expires_in

    async def refresh_tokens(self, refresh_token: str) -> tuple[str, str, int]:
        payload = decode_token(refresh_token, "refresh", self.settings)
        jti = str(payload.get("jti", ""))
        user_id = int(payload["sub"])

        if self.redis is not None and jti:
            try:
                revoked = await self.redis.get(f"{REFRESH_BLACKLIST_PREFIX}{jti}")
                if revoked:
                    raise UnauthorizedError("Refresh Token 已失效，请重新登录")
            except UnauthorizedError:
                raise
            except Exception as exc:
                logger.warning("refresh_blacklist_check_degraded", error=str(exc))

        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise UnauthorizedError("用户不存在")

        # 轮换 Refresh Token 并把旧 jti 写入黑名单防重放
        if self.redis is not None and jti:
            ttl = self.settings.refresh_token_expire_days * 86400
            try:
                await self.redis.set(f"{REFRESH_BLACKLIST_PREFIX}{jti}", "1", ex=ttl)
            except Exception as exc:
                logger.warning("refresh_blacklist_write_degraded", error=str(exc))

        access_token, _, expires_in = create_token(user.id, "access", self.settings)
        new_refresh_token, _, _ = create_token(user.id, "refresh", self.settings)
        return access_token, new_refresh_token, expires_in

    async def get_current_user(self, access_token: str) -> User:
        payload = decode_token(access_token, "access", self.settings)
        user_id = int(payload["sub"])
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise UnauthorizedError("用户不存在或已注销")
        return user

    async def get_user_info(self, target_user_id: int, viewer_id: int) -> tuple[User, bool]:
        user = await self.user_repo.get_by_id(target_user_id)
        if user is None:
            raise NotFoundError("用户不存在")
        return user, (target_user_id == viewer_id)

    async def upload_avatar(
        self,
        user_id: int,
        filename: str,
        content_type: str,
        chunks: AsyncIterator[bytes],
    ) -> User:
        if self.storage is None:
            raise BadRequestError("存储服务未配置")
        ext = validate_extension(filename, ALLOWED_IMAGE_EXTS, "头像")
        key = f"avatars/{generate_id()}{ext}"
        url = await self.storage.save_stream(
            key=key,
            chunks=chunks,
            content_type=content_type or "image/jpeg",
            max_bytes=self.settings.max_cover_mb * 1024 * 1024,
        )
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise NotFoundError("用户不存在")
        try:
            await self.user_repo.update_avatar(user, url)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return user

    async def generate_mfa_qrcode(self, user_id: int) -> tuple[str, str]:
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise NotFoundError("用户不存在")
        secret = pyotp.random_base32()
        secret_enc = encrypt_secret(secret, self.settings)
        try:
            # 暂存未激活密钥（mfa_enabled=False），绑定验证通过后再激活
            await self.user_repo.update_mfa(user, secret_enc, enabled=False)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        otpauth_url = pyotp.TOTP(secret).provisioning_uri(name=user.username, issuer_name="AcFun")
        img = qrcode.make(otpauth_url)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return otpauth_url, f"data:image/png;base64,{b64}"

    async def bind_mfa(self, user_id: int, code: str) -> bool:
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise NotFoundError("用户不存在")
        if not user.mfa_secret_enc:
            raise BadRequestError("请先调用 /auth/mfa/qrcode 生成绑定二维码")
        secret = decrypt_secret(user.mfa_secret_enc, self.settings)
        if not pyotp.TOTP(secret).verify(code.strip(), valid_window=1):
            raise BadRequestError("MFA 验证码不正确")
        try:
            await self.user_repo.update_mfa(user, user.mfa_secret_enc, enabled=True)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return True
