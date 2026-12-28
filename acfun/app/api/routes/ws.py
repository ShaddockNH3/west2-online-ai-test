"""WebSocket 实时聊天与房间历史/在线查询路由。"""

from __future__ import annotations

import asyncio
import contextlib
import json

from fastapi import APIRouter, Depends, Path, Query, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, get_redis, get_ws_hub
from app.core.exceptions import UnauthorizedError
from app.core.logging import get_logger
from app.core.metrics import WS_ACTIVE_CONNECTIONS
from app.models.user import User
from app.schemas.chat import WsMessageItem, WsOnlineData
from app.schemas.common import ApiResponse, PageData, ok
from app.services.auth_service import AuthService
from app.services.ws_service import WsChatService, WsRoomHub

logger = get_logger("api.ws")
router = APIRouter(tags=["WebSocket 实时聊天"])


async def _subscribe_room(
    redis: Redis,
    channel: str,
    ws: WebSocket,
) -> None:
    """监听 Redis Pub/Sub 频道并转发至当前 WebSocket 客户端。"""
    pubsub = redis.pubsub()
    await pubsub.subscribe(channel)
    try:
        async for raw in pubsub.listen():
            if raw.get("type") == "message":
                data = raw.get("data")
                if isinstance(data, str):
                    await ws.send_text(data)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("ws_pubsub_listener_stopped", channel=channel, error=str(exc))
    finally:
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()


@router.websocket("/ws/chat")
async def websocket_chat(
    websocket: WebSocket,
    room_id: str = Query(default="lobby", min_length=1, max_length=64),
    token: str | None = Query(default=None),
):
    raw_token = token or websocket.headers.get("Access-Token")
    if not raw_token:
        auth = websocket.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            raw_token = auth[7:].strip()
    if not raw_token:
        await websocket.close(code=4401, reason="missing token")
        return

    session_factory = websocket.app.state.session_factory
    settings = websocket.app.state.settings
    redis: Redis | None = getattr(websocket.app.state, "redis", None)
    hub: WsRoomHub = websocket.app.state.ws_hub

    try:
        async with session_factory() as db:
            user = await AuthService(db, settings, redis=redis).get_current_user(raw_token)
    except UnauthorizedError:
        await websocket.close(code=4401, reason="invalid token")
        return

    await websocket.accept()
    WS_ACTIVE_CONNECTIONS.inc()
    await hub.register(room_id, user.id, websocket, redis)

    sub_task: asyncio.Task | None = None
    if redis is not None:
        sub_task = asyncio.create_task(_subscribe_room(redis, hub.channel_name(room_id), websocket))

    try:
        # 首次连接推送最近 20 条房间历史消息
        async with session_factory() as db:
            history, _ = await WsChatService(db).list_messages(room_id, 1, 20)
        history.reverse()
        await websocket.send_text(
            json.dumps(
                {
                    "type": "history",
                    "room_id": room_id,
                    "items": [
                        {
                            "id": str(m.id),
                            "room_id": m.room_id,
                            "sender_id": str(m.sender_id),
                            "content": m.content,
                            "created_at": m.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                        }
                        for m in history
                    ],
                },
                ensure_ascii=False,
            )
        )

        while True:
            text = (await websocket.receive_text()).strip()
            if not text:
                continue
            if text == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
                continue
            async with session_factory() as db:
                saved = await WsChatService(db).save_message(room_id, user.id, text[:1000])
            payload = {
                "type": "message",
                "id": str(saved.id),
                "room_id": saved.room_id,
                "sender_id": str(saved.sender_id),
                "sender_name": user.username,
                "content": saved.content,
                "created_at": saved.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
            await hub.publish_message(room_id, payload, redis)
    except WebSocketDisconnect:
        pass
    finally:
        if sub_task is not None:
            sub_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sub_task
        await hub.unregister(room_id, user.id, websocket, redis)
        WS_ACTIVE_CONNECTIONS.dec()


@router.get("/api/ws/rooms/{room_id}/messages", response_model=ApiResponse[PageData[WsMessageItem]])
async def list_room_messages(
    room_id: str = Path(..., min_length=1, max_length=64),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    items, total = await WsChatService(db).list_messages(room_id, page_num, page_size)
    return ok(PageData(items=[WsMessageItem.model_validate(m) for m in items], total=total))


@router.get("/api/ws/rooms/{room_id}/online", response_model=ApiResponse[WsOnlineData])
async def room_online(
    room_id: str = Path(..., min_length=1, max_length=64),
    _: User = Depends(get_current_user),
    redis: Redis | None = Depends(get_redis),
    hub: WsRoomHub = Depends(get_ws_hub),
):
    user_ids = await hub.get_online_users(room_id, redis)
    return ok(WsOnlineData(room_id=room_id, online_count=len(user_ids), user_ids=user_ids))
