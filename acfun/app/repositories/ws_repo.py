"""WebSocket 实时聊天消息仓储。"""

from __future__ import annotations

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import WsMessage


class WsMessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, message: WsMessage) -> WsMessage:
        self.session.add(message)
        await self.session.flush()
        return message

    async def list_by_room(
        self, room_id: str, page_num: int, page_size: int
    ) -> tuple[list[WsMessage], int]:
        count_stmt = select(func.count(WsMessage.id)).where(WsMessage.room_id == room_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            select(WsMessage)
            .where(WsMessage.room_id == room_id)
            .order_by(desc(WsMessage.created_at), desc(WsMessage.id))
            .offset(offset)
            .limit(page_size)
        )
        return list((await self.session.execute(stmt)).scalars().all()), total
