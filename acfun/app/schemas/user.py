"""用户与认证相关 Schema。"""

from pydantic import BaseModel, ConfigDict

from app.schemas.common import DateTimeStr, SnowflakeId


class UserBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: SnowflakeId
    username: str
    avatar_url: str


class UserPublic(UserBrief):
    created_at: DateTimeStr
    updated_at: DateTimeStr
    mfa_enabled: bool | None = None


class AuthTokens(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class LoginData(BaseModel):
    user: UserPublic
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class MfaQrCodeData(BaseModel):
    otpauth_url: str
    qrcode_base64: str


class MfaBindData(BaseModel):
    mfa_enabled: bool
