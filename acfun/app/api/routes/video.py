"""视频路由：投稿、发布列表、多条件 AND 搜索、热门排行榜、视频流与分片上传。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Path, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    get_app_settings,
    get_current_user,
    get_db,
    get_redis,
    get_session_factory,
    get_storage,
    iter_upload_file,
    limit_upload,
)
from app.clients.storage_client import StorageClient
from app.core.config import Settings
from app.core.exceptions import BadRequestError
from app.models.user import User
from app.schemas.common import ApiResponse, PageData, ok
from app.schemas.video import (
    FeedPage,
    PopularVideoPage,
    UploadInitData,
    UploadInitRequest,
    UploadPartData,
    VideoItem,
)
from app.services.common import parse_snowflake_id
from app.services.video_service import VideoService, get_popular_videos_fast

router = APIRouter(prefix="/video", tags=["视频"])


@router.post(
    "/publish",
    response_model=ApiResponse[VideoItem],
    status_code=201,
    dependencies=[Depends(limit_upload)],
)
async def publish_video(
    title: str = Form(...),
    description: str = Form(default=""),
    data: UploadFile = File(...),
    cover: UploadFile | None = File(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    redis: Redis | None = Depends(get_redis),
    storage: StorageClient | None = Depends(get_storage),
):
    service = VideoService(db, settings, redis=redis, storage=storage)
    video = await service.publish(
        user_id=current_user.id,
        title=title,
        description=description,
        video_filename=data.filename or "",
        video_content_type=data.content_type or "video/mp4",
        video_chunks=iter_upload_file(data),
        cover_filename=cover.filename if cover else None,
        cover_content_type=cover.content_type if cover else None,
        cover_chunks=iter_upload_file(cover) if cover else None,
    )
    return ok(VideoItem.model_validate(video))


@router.get("/list", response_model=ApiResponse[PageData[VideoItem]])
async def list_videos(
    user_id: str = Query(...),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = VideoService(db, settings)
    items, total = await service.list_by_user(
        parse_snowflake_id(user_id, "user_id"), page_num, page_size
    )
    return ok(PageData(items=[VideoItem.model_validate(v) for v in items], total=total))


@router.post("/search", response_model=ApiResponse[PageData[VideoItem]])
async def search_videos(
    keywords: str | None = Form(default=None),
    from_date: str | None = Form(default=None),
    to_date: str | None = Form(default=None),
    username: str | None = Form(default=None),
    page_num: int = Form(default=1),
    page_size: int = Form(default=10),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = VideoService(db, settings)
    items, total = await service.search(
        keywords=keywords,
        from_date=from_date,
        to_date=to_date,
        username=username,
        page_num=page_num,
        page_size=page_size,
    )
    return ok(PageData(items=[VideoItem.model_validate(v) for v in items], total=total))


@router.get("/popular", response_model=ApiResponse[PopularVideoPage])
async def popular_videos(
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    settings: Settings = Depends(get_app_settings),
    redis: Redis | None = Depends(get_redis),
):
    data = await get_popular_videos_fast(
        session_factory=session_factory,
        settings=settings,
        redis=redis,
        page_num=page_num,
        page_size=page_size,
    )
    # 缓存数据已预序列化为最终契约格式，直接 JSONResponse 跳过 Pydantic 二次校验
    return JSONResponse(content={"base": {"code": 10000, "msg": "success"}, "data": data})


@router.get("/feed", response_model=ApiResponse[FeedPage])
async def video_feed(
    latest_time: int | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = VideoService(db, settings)
    items, next_time = await service.feed(latest_time, limit)
    return ok(FeedPage(items=[VideoItem.model_validate(v) for v in items], next_time=next_time))


@router.post("/upload/init", response_model=ApiResponse[UploadInitData], status_code=201)
async def init_upload(
    body: UploadInitRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    service = VideoService(db, settings)
    up = await service.init_multipart_upload(
        user_id=current_user.id,
        title=body.title,
        description=body.description,
        filename=body.filename,
        total_size=body.total_size,
    )
    return ok(UploadInitData(upload_id=up.id, part_size=up.part_size, status=up.status))


@router.put("/upload/{upload_id}/parts/{part_number}", response_model=ApiResponse[UploadPartData])
async def upload_part(
    request: Request,
    upload_id: str = Path(...),
    part_number: int = Path(..., ge=1, le=10000),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    storage: StorageClient | None = Depends(get_storage),
):
    max_part_bytes = settings.part_size_mb * 1024 * 1024
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > max_part_bytes:
        raise BadRequestError("单个分片超过约定大小")
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > max_part_bytes:
            raise BadRequestError("单个分片超过约定大小")
        buf.extend(chunk)
    data = bytes(buf)
    uid = parse_snowflake_id(upload_id, "upload_id")
    service = VideoService(db, settings, storage=storage)
    size, etag = await service.upload_part(
        user_id=current_user.id,
        upload_id=uid,
        part_number=part_number,
        data=data,
    )
    return ok(UploadPartData(upload_id=uid, part_number=part_number, size=size, etag=etag))


@router.post("/upload/{upload_id}/complete", response_model=ApiResponse[VideoItem])
async def complete_upload(
    upload_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    redis: Redis | None = Depends(get_redis),
    storage: StorageClient | None = Depends(get_storage),
):
    uid = parse_snowflake_id(upload_id, "upload_id")
    service = VideoService(db, settings, redis=redis, storage=storage)
    video = await service.complete_multipart_upload(user_id=current_user.id, upload_id=uid)
    return ok(VideoItem.model_validate(video))
