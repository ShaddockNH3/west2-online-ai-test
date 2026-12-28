"""对象存储适配器：支持本地目录（local）与 MinIO S3 兼容存储（minio），同步 SDK 统一走 to_thread。"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import shutil
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol

from minio import Minio
from minio.commonconfig import ComposeSource

from app.core.config import Settings
from app.core.exceptions import BadRequestError
from app.core.logging import get_logger

logger = get_logger("storage")


class StorageClient(Protocol):
    backend_name: str

    async def ensure_ready(self) -> None: ...

    async def save_stream(
        self, key: str, chunks: AsyncIterator[bytes], content_type: str, max_bytes: int
    ) -> str: ...

    async def save_part(self, upload_id: int, part_number: int, data: bytes) -> tuple[int, str]: ...

    async def compose_parts(
        self, upload_id: int, part_numbers: list[int], dest_key: str, content_type: str
    ) -> str: ...

    async def cleanup_parts(self, upload_id: int) -> None: ...

    async def ping(self) -> bool: ...


class LocalStorageClient:
    """本地目录存储实现（开发与单测默认使用）。"""

    backend_name = "local"

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, key: str) -> Path:
        target = (self.base_dir / key.lstrip("/")).resolve()
        if not str(target).startswith(str(self.base_dir)):
            raise BadRequestError("非法存储路径")
        return target

    def _parts_dir(self, upload_id: int) -> Path:
        return self._safe_path(f"_parts/{upload_id}")

    async def ensure_ready(self) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)

    async def save_stream(
        self, key: str, chunks: AsyncIterator[bytes], content_type: str, max_bytes: int
    ) -> str:
        _ = content_type
        target = self._safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        try:
            with target.open("wb") as fp:
                async for chunk in chunks:
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > max_bytes:
                        raise BadRequestError(f"文件大小超过上限（{max_bytes // (1024 * 1024)}MB）")
                    await asyncio.to_thread(fp.write, chunk)
        except Exception:
            if target.exists():
                target.unlink(missing_ok=True)
            raise
        if written == 0:
            target.unlink(missing_ok=True)
            raise BadRequestError("上传文件不能为空")
        return f"/uploads/{key.lstrip('/')}"

    async def save_part(self, upload_id: int, part_number: int, data: bytes) -> tuple[int, str]:
        pdir = self._parts_dir(upload_id)
        pdir.mkdir(parents=True, exist_ok=True)
        part_path = pdir / f"{part_number:06d}.part"
        await asyncio.to_thread(part_path.write_bytes, data)
        etag = hashlib.md5(data).hexdigest()
        return len(data), etag

    async def compose_parts(
        self, upload_id: int, part_numbers: list[int], dest_key: str, content_type: str
    ) -> str:
        _ = content_type
        pdir = self._parts_dir(upload_id)
        dest = self._safe_path(dest_key)
        dest.parent.mkdir(parents=True, exist_ok=True)

        def _merge() -> None:
            with dest.open("wb") as out:
                for num in sorted(part_numbers):
                    part_file = pdir / f"{num:06d}.part"
                    if not part_file.exists():
                        raise BadRequestError(f"缺少分片 {num}")
                    with part_file.open("rb") as src:
                        shutil.copyfileobj(src, out, length=1024 * 1024)

        await asyncio.to_thread(_merge)
        await self.cleanup_parts(upload_id)
        return f"/uploads/{dest_key.lstrip('/')}"

    async def cleanup_parts(self, upload_id: int) -> None:
        pdir = self._parts_dir(upload_id)
        if pdir.exists():
            await asyncio.to_thread(shutil.rmtree, pdir, True)

    async def ping(self) -> bool:
        return self.base_dir.exists() and self.base_dir.is_dir()


class MinioStorageClient:
    """MinIO 对象存储实现（Docker Compose 默认使用；所有同步 SDK 调用均经 to_thread）。"""

    backend_name = "minio"

    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.minio_bucket
        self.public_url = settings.minio_public_url.rstrip("/")
        self._client = Minio(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )

    def _public_object_url(self, key: str) -> str:
        return f"{self.public_url}/{self.bucket}/{key.lstrip('/')}"

    def _ensure_bucket_sync(self) -> None:
        if not self._client.bucket_exists(self.bucket):
            self._client.make_bucket(self.bucket)
            policy = {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"AWS": ["*"]},
                        "Action": ["s3:GetObject"],
                        "Resource": [f"arn:aws:s3:::{self.bucket}/*"],
                    }
                ],
            }
            self._client.set_bucket_policy(self.bucket, json.dumps(policy))

    async def ensure_ready(self) -> None:
        await asyncio.to_thread(self._ensure_bucket_sync)

    async def save_stream(
        self, key: str, chunks: AsyncIterator[bytes], content_type: str, max_bytes: int
    ) -> str:
        # 超过 5MB 自动溢盘到临时文件，防止多人并发传 50MB 大视频撑爆 API 内存
        total_written = 0
        with tempfile.SpooledTemporaryFile(max_size=5 * 1024 * 1024) as spooled:
            async for chunk in chunks:
                if not chunk:
                    continue
                total_written += len(chunk)
                if total_written > max_bytes:
                    raise BadRequestError(f"文件大小超过上限（{max_bytes // (1024 * 1024)}MB）")
                await asyncio.to_thread(spooled.write, chunk)
            if total_written == 0:
                raise BadRequestError("上传文件不能为空")
            spooled.seek(0)

            def _put() -> None:
                self._ensure_bucket_sync()
                self._client.put_object(
                    bucket_name=self.bucket,
                    object_name=key.lstrip("/"),
                    data=spooled,
                    length=total_written,
                    content_type=content_type,
                )

            await asyncio.to_thread(_put)
        return self._public_object_url(key)

    async def save_part(self, upload_id: int, part_number: int, data: bytes) -> tuple[int, str]:
        part_key = f"_parts/{upload_id}/{part_number:06d}.part"

        def _put_part() -> str:
            self._ensure_bucket_sync()
            result = self._client.put_object(
                bucket_name=self.bucket,
                object_name=part_key,
                data=io.BytesIO(data),
                length=len(data),
                content_type="application/octet-stream",
            )
            return result.etag or hashlib.md5(data).hexdigest()

        etag = await asyncio.to_thread(_put_part)
        return len(data), etag

    async def compose_parts(
        self, upload_id: int, part_numbers: list[int], dest_key: str, content_type: str
    ) -> str:
        sorted_nums = sorted(part_numbers)
        part_keys = [f"_parts/{upload_id}/{num:06d}.part" for num in sorted_nums]
        min_s3_part_size = 5 * 1024 * 1024

        def _compose() -> None:
            # S3/MinIO compose_object 要求所有非末尾分片 >= 5MB；小分片回退合并上传
            can_server_compose = True
            for pk in part_keys[:-1]:
                stat = self._client.stat_object(self.bucket, pk)
                if (stat.size or 0) < min_s3_part_size:
                    can_server_compose = False
                    break

            if can_server_compose and len(part_keys) > 0:
                sources = [ComposeSource(self.bucket, pk) for pk in part_keys]
                self._client.compose_object(self.bucket, dest_key.lstrip("/"), sources)
                return

            total_len = 0
            with tempfile.SpooledTemporaryFile(max_size=5 * 1024 * 1024) as merged:
                for pk in part_keys:
                    resp = self._client.get_object(self.bucket, pk)
                    try:
                        for data_chunk in resp.stream(1024 * 1024):
                            merged.write(data_chunk)
                            total_len += len(data_chunk)
                    finally:
                        resp.close()
                        resp.release_conn()
                merged.seek(0)
                self._client.put_object(
                    bucket_name=self.bucket,
                    object_name=dest_key.lstrip("/"),
                    data=merged,
                    length=total_len,
                    content_type=content_type,
                )

        await asyncio.to_thread(_compose)
        await self.cleanup_parts(upload_id)
        return self._public_object_url(dest_key)

    async def cleanup_parts(self, upload_id: int) -> None:
        prefix = f"_parts/{upload_id}/"

        def _cleanup() -> None:
            objects = list(self._client.list_objects(self.bucket, prefix=prefix, recursive=True))
            for obj in objects:
                self._client.remove_object(self.bucket, obj.object_name)

        try:
            await asyncio.to_thread(_cleanup)
        except Exception as exc:
            logger.warning("minio_cleanup_failed", upload_id=upload_id, error=str(exc))

    async def ping(self) -> bool:
        try:
            return await asyncio.to_thread(self._client.bucket_exists, self.bucket)
        except Exception:
            return False


def create_storage_client(settings: Settings) -> StorageClient:
    """根据配置创建对象存储适配器。"""
    if settings.storage_backend == "minio":
        return MinioStorageClient(settings)
    return LocalStorageClient(settings.upload_path)
