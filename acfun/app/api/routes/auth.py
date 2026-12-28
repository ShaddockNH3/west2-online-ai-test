"""用户与认证路由：注册、登录、用户信息、双 Token 刷新、上传头像与 MFA。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    extract_refresh_token,
    get_app_settings,
    get_current_user,
    get_db,
    get_redis,
    get_storage,
    iter_upload_file,
    limit_login,
    limit_upload,
)
from app.clients.storage_client import StorageClient
from app.core.config import Settings
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.user import AuthTokens, LoginData, MfaBindData, MfaQrCodeData, UserPublic
from app.services.auth_service import AuthService
from app.services.common import parse_snowflake_id

router = APIRouter(tags=["用户与认证"])


@router.post("/user/register", response_model=ApiResponse[UserPublic], status_code=201)
async def register(
    username: str = Form(...),
    password: str = Form(...),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = AuthService(db, settings)
    user = await service.register(username, password)
    return ok(
        UserPublic(
            id=user.id,
            username=user.username,
            avatar_url=user.avatar_url,
            created_at=user.created_at,
            updated_at=user.updated_at,
            mfa_enabled=user.mfa_enabled,
        )
    )


@router.post(
    "/user/login",
    response_model=ApiResponse[LoginData],
    dependencies=[Depends(limit_login)],
)
async def login(
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
    code: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    redis: Redis | None = Depends(get_redis),
):
    service = AuthService(db, settings, redis=redis)
    user, access_token, refresh_token, expires_in = await service.login(username, password, code)
    response.headers["Access-Token"] = access_token
    response.headers["Refresh-Token"] = refresh_token
    return ok(
        LoginData(
            user=UserPublic(
                id=user.id,
                username=user.username,
                avatar_url=user.avatar_url,
                created_at=user.created_at,
                updated_at=user.updated_at,
                mfa_enabled=user.mfa_enabled,
            ),
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
        )
    )


@router.get("/user/info", response_model=ApiResponse[UserPublic])
async def user_info(
    user_id: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    target_id = parse_snowflake_id(user_id, "user_id") if user_id else current_user.id
    service = AuthService(db, settings)
    user, is_self = await service.get_user_info(target_id, current_user.id)
    return ok(
        UserPublic(
            id=user.id,
            username=user.username,
            avatar_url=user.avatar_url,
            created_at=user.created_at,
            updated_at=user.updated_at,
            # 安全边界：mfa_enabled 仅本人查询时返回
            mfa_enabled=user.mfa_enabled if is_self else None,
        )
    )


@router.post("/auth/refresh", response_model=ApiResponse[AuthTokens])
async def refresh_token(
    response: Response,
    token: str = Depends(extract_refresh_token),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    redis: Redis | None = Depends(get_redis),
):
    service = AuthService(db, settings, redis=redis)
    access_token, new_refresh, expires_in = await service.refresh_tokens(token)
    response.headers["Access-Token"] = access_token
    response.headers["Refresh-Token"] = new_refresh
    return ok(
        AuthTokens(
            access_token=access_token,
            refresh_token=new_refresh,
            expires_in=expires_in,
        )
    )


@router.put(
    "/user/avatar/upload",
    response_model=ApiResponse[UserPublic],
    dependencies=[Depends(limit_upload)],
)
async def upload_avatar(
    data: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    storage: StorageClient | None = Depends(get_storage),
):
    service = AuthService(db, settings, storage=storage)
    user = await service.upload_avatar(
        user_id=current_user.id,
        filename=data.filename or "",
        content_type=data.content_type or "image/jpeg",
        chunks=iter_upload_file(data),
    )
    return ok(
        UserPublic(
            id=user.id,
            username=user.username,
            avatar_url=user.avatar_url,
            created_at=user.created_at,
            updated_at=user.updated_at,
            mfa_enabled=user.mfa_enabled,
        )
    )


@router.get("/auth/mfa/qrcode", response_model=ApiResponse[MfaQrCodeData])
async def get_mfa_qrcode(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = AuthService(db, settings)
    otpauth_url, qrcode_b64 = await service.generate_mfa_qrcode(current_user.id)
    return ok(MfaQrCodeData(otpauth_url=otpauth_url, qrcode_base64=qrcode_b64))


@router.post("/auth/mfa/bind", response_model=ApiResponse[MfaBindData])
async def bind_mfa(
    code: str = Form(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = AuthService(db, settings)
    enabled = await service.bind_mfa(current_user.id, code)
    return ok(MfaBindData(mfa_enabled=enabled))
