"""WebSocket 实时聊天服务：Redis 在线态/PubSub 多实例广播 + PostgreSQL 历史持久化。"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Protocol

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.id_gen import generate_id
from app.core.logging import get_logger
from app.models.chat import WsMessage
from app.repositories.ws_repo import WsMessageRepository
from app.services.common import validate_pagination

logger = get_logger("ws_service")


class WsConnection(Protocol):
    async def send_text(self, data: str) -> None: ...


class WsRoomHub:
    """单进程连接表 + Redis Pub/Sub 跨实例广播中心。"""

    def __init__(self) -> None:
        self._rooms: dict[str, set[WsConnection]] = defaultdict(set)

    @staticmethod
    def online_key(room_id: str) -> str:
        return f"acfun:ws:online:{room_id}"

    @staticmethod
    def channel_name(room_id: str) -> str:
        return f"acfun:ws:room:{room_id}"

    async def register(
        self, room_id: str, user_id: int, conn: WsConnection, redis: Redis | None
    ) -> None:
        self._rooms[room_id].add(conn)
        if redis is not None:
            try:
                key = self.online_key(room_id)
                await redis.sadd(key, str(user_id))
                await redis.expire(key, 3600)
            except Exception as exc:
                logger.warning("ws_redis_register_degraded", room_id=room_id, error=str(exc))

    async def unregister(
        self, room_id: str, user_id: int, conn: WsConnection, redis: Redis | None
    ) -> None:
        self._rooms[room_id].discard(conn)
        if not self._rooms[room_id]:
            self._rooms.pop(room_id, None)
        if redis is not None:
            try:
                await redis.srem(self.online_key(room_id), str(user_id))
            except Exception as exc:
                logger.warning("ws_redis_unregister_degraded", room_id=room_id, error=str(exc))

    async def broadcast_local(self, room_id: str, payload: str) -> None:
        conns = list(self._rooms.get(room_id, ()))
        if not conns:
            return
        await asyncio.gather(
            *(self._safe_send(conn, payload) for conn in conns),
            return_exceptions=True,
        )

    @staticmethod
    async def _safe_send(conn: WsConnection, payload: str) -> None:
        await conn.send_text(payload)

    async def publish_message(self, room_id: str, payload_dict: dict, redis: Redis | None) -> None:
        raw = json.dumps(payload_dict, ensure_ascii=False)
        if redis is not None:
            try:
                receivers = await redis.publish(self.channel_name(room_id), raw)
                if receivers > 0:
                    return
            except Exception as exc:
                logger.warning("ws_redis_publish_degraded", room_id=room_id, error=str(exc))
        await self.broadcast_local(room_id, raw)

    async def get_online_users(self, room_id: str, redis: Redis | None) -> list[str]:
        if redis is not None:
            try:
                members = await redis.smembers(self.online_key(room_id))
                return sorted(str(m) for m in members)
            except Exception as exc:
                logger.warning("ws_redis_online_degraded", room_id=room_id, error=str(exc))
        return []


class WsChatService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = WsMessageRepository(session)

    async def save_message(self, room_id: str, sender_id: int, content: str) -> WsMessage:
        msg = WsMessage(
            id=generate_id(),
            room_id=room_id,
            sender_id=sender_id,
            content=content.strip(),
        )
        try:
            await self.repo.create(msg)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return msg

    async def list_messages(
        self, room_id: str, page_num: int, page_size: int
    ) -> tuple[list[WsMessage], int]:
        validate_pagination(page_num, page_size)
        return await self.repo.list_by_room(room_id, page_num, page_size)
