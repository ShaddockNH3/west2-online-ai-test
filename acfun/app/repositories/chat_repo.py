"""AI 对话会话、消息与反馈仓储。"""

from __future__ import annotations

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.models.base import utcnow
from app.models.chat import ChatFeedback, ChatMessage, ChatSession


class ChatRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_session(self, chat_session: ChatSession) -> ChatSession:
        self.session.add(chat_session)
        await self.session.flush()
        return chat_session

    async def get_session(self, session_id: int) -> ChatSession | None:
        stmt = select(ChatSession).where(ChatSession.id == session_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def touch_session(self, session_id: int) -> None:
        chat_session = await self.get_session(session_id)
        if chat_session is not None:
            chat_session.updated_at = utcnow()
            await self.session.flush()

    async def list_sessions_by_user(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[ChatSession], int]:
        count_stmt = select(func.count(ChatSession.id)).where(ChatSession.user_id == user_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            select(ChatSession)
            .where(ChatSession.user_id == user_id)
            .order_by(desc(ChatSession.updated_at), desc(ChatSession.id))
            .offset(offset)
            .limit(page_size)
        )
        return list((await self.session.execute(stmt)).scalars().all()), total

    async def create_message(self, message: ChatMessage) -> ChatMessage:
        self.session.add(message)
        await self.session.flush()
        return message

    async def get_message(self, message_id: int) -> ChatMessage | None:
        stmt = select(ChatMessage).where(ChatMessage.id == message_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_messages(
        self, session_id: int, page_num: int, page_size: int
    ) -> tuple[list[ChatMessage], int]:
        count_stmt = select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        offset = (page_num - 1) * page_size
        stmt = (
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            .offset(offset)
            .limit(page_size)
        )
        return list((await self.session.execute(stmt)).scalars().all()), total

    async def list_recent_messages(self, session_id: int, limit: int = 12) -> list[ChatMessage]:
        stmt = (
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(desc(ChatMessage.created_at), desc(ChatMessage.id))
            .limit(limit)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        items.reverse()
        return items

    async def upsert_feedback(self, feedback: ChatFeedback) -> ChatFeedback:
        stmt = select(ChatFeedback).where(
            ChatFeedback.user_id == feedback.user_id,
            ChatFeedback.message_id == feedback.message_id,
        )
        existing = (await self.session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            existing.rating = feedback.rating
            existing.reason = feedback.reason
            existing.comment = feedback.comment
            await self.session.flush()
            return existing
        self.session.add(feedback)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise ConflictError("已对该消息提交过反馈") from exc
        return feedback
