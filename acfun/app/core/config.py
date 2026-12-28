"""环境变量配置管理（基于 pydantic-settings）。"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """应用全局配置。"""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    app_name: str = "AcFun API"
    debug: bool = True

    worker_id: int = 1

    database_url: str = "postgresql+asyncpg://acfun:acfun@localhost:5432/acfun"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    redis_url: str = "redis://localhost:6379/0"
    redis_socket_timeout: float = 0.5

    storage_backend: Literal["local", "minio"] = "local"
    upload_dir: str = "./uploads"
    max_video_mb: int = 50
    max_cover_mb: int = 5
    part_size_mb: int = 5
    stale_upload_hours: int = 24

    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "acfun"
    minio_secure: bool = False
    minio_public_url: str = "http://localhost:9000"

    job_queue_mode: Literal["inline", "arq"] = "inline"

    jwt_secret_key: str = "change-me-to-a-long-random-secret-key-in-production"
    mfa_encryption_key: str = ""
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    ranking_cache_ttl: int = 60
    ranking_cache_jitter: int = 10
    ranking_cache_empty_ttl: int = 10
    ranking_cache_max_pages: int = 5

    rate_limit_enabled: bool = True
    rate_limit_login_per_min: int = 30
    rate_limit_chat_per_min: int = 20
    rate_limit_upload_per_min: int = 20

    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 15.0

    cors_origins: str = "http://localhost:3000,http://localhost:5173"

    @field_validator("worker_id")
    @classmethod
    def validate_worker_id(cls, value: int) -> int:
        if not 0 <= value <= 1023:
            raise ValueError("WORKER_ID 必须在 0~1023 范围内")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        if not path.is_absolute():
            return (BASE_DIR / path).resolve()
        return path

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_base_url.strip() and self.llm_api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取缓存后的全局配置实例。"""
    return Settings()
