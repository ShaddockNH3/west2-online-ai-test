"""AI 对话业务服务：归属越权校验、两段式短事务 SSE 流式编排与反馈落库。"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.llm_client import LLMClient
from app.core.exceptions import BadRequestError, NotFoundError, PermissionDeniedError
from app.core.id_gen import generate_id
from app.core.logging import get_logger
from app.core.metrics import SSE_ACTIVE_STREAMS
from app.models.chat import ChatFeedback, ChatMessage, ChatSession
from app.repositories.chat_repo import ChatRepository
from app.services.common import validate_pagination

logger = get_logger("chat_service")


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class ChatService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.chat_repo = ChatRepository(session)

    async def list_sessions(
        self, user_id: int, page_num: int, page_size: int
    ) -> tuple[list[ChatSession], int]:
        validate_pagination(page_num, page_size)
        return await self.chat_repo.list_sessions_by_user(user_id, page_num, page_size)

    async def list_messages(
        self, user_id: int, session_id: int, page_num: int, page_size: int
    ) -> tuple[list[ChatMessage], int]:
        validate_pagination(page_num, page_size)
        chat_session = await self.chat_repo.get_session(session_id)
        if chat_session is None:
            raise NotFoundError("对话会话不存在")
        if chat_session.user_id != user_id:
            raise PermissionDeniedError("无权查看他人的对话历史")
        return await self.chat_repo.list_messages(session_id, page_num, page_size)

    async def submit_feedback(
        self,
        *,
        user_id: int,
        message_id: int,
        rating: str,
        reason: str,
        comment: str,
    ) -> ChatFeedback:
        message = await self.chat_repo.get_message(message_id)
        if message is None:
            raise NotFoundError("对话消息不存在")
        chat_session = await self.chat_repo.get_session(message.session_id)
        if chat_session is None or chat_session.user_id != user_id:
            raise PermissionDeniedError("无权对他人的对话消息提交反馈")
        if message.role != "assistant":
            raise BadRequestError("仅允许对助手回复消息提交反馈")

        fb = ChatFeedback(
            id=generate_id(),
            user_id=user_id,
            message_id=message_id,
            rating=rating,
            reason=reason.strip(),
            comment=comment.strip(),
        )
        try:
            saved = await self.chat_repo.upsert_feedback(fb)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return saved


async def stream_chat_events(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    llm_client: LLMClient,
    user_id: int,
    user_message: str,
    session_id: int | None,
    is_disconnected: Callable[[], Awaitable[bool]],
    mock_delay_seconds: float = 0.05,
) -> AsyncIterator[str]:
    """两段式短事务 SSE 流式对话生成器：流式吐字期间绝不占用数据库连接。"""
    # 阶段一：短事务创建/校验会话、写入用户消息并读取最近上下文后立即释放连接
    async with session_factory() as db:
        repo = ChatRepository(db)
        if session_id is None:
            title = user_message.strip()[:40] or "新对话"
            chat_session = ChatSession(id=generate_id(), user_id=user_id, title=title)
            await repo.create_session(chat_session)
            active_session_id = chat_session.id
        else:
            existing = await repo.get_session(session_id)
            if existing is None:
                raise NotFoundError("对话会话不存在")
            if existing.user_id != user_id:
                raise PermissionDeniedError("无权向他人的会话发送消息")
            active_session_id = existing.id

        await repo.create_message(
            ChatMessage(
                id=generate_id(),
                session_id=active_session_id,
                role="user",
                content=user_message.strip(),
            )
        )
        await repo.touch_session(active_session_id)
        history = await repo.list_recent_messages(active_session_id, limit=12)
        await db.commit()

    llm_messages = [{"role": m.role, "content": m.content} for m in history]
    collected: list[str] = []
    interrupted = False
    error_text: str | None = None

    SSE_ACTIVE_STREAMS.inc()
    try:
        yield _sse_event("meta", {"session_id": str(active_session_id)})
        stream = llm_client.stream_chat(llm_messages, mock_delay_seconds=mock_delay_seconds)
        try:
            async for delta in stream:
                if await is_disconnected():
                    interrupted = True
                    logger.info(
                        "sse_client_disconnected",
                        session_id=str(active_session_id),
                        user_id=str(user_id),
                        chars_sent=sum(len(x) for x in collected),
                    )
                    break
                collected.append(delta)
                yield _sse_event("delta", {"content": delta})
        finally:
            await stream.aclose()
    except asyncio.CancelledError:
        interrupted = True
        logger.info(
            "sse_stream_cancelled",
            session_id=str(active_session_id),
            user_id=str(user_id),
            chars_sent=sum(len(x) for x in collected),
        )
        raise
    except Exception as exc:
        error_text = str(exc)
        logger.error("sse_stream_error", session_id=str(active_session_id), error=error_text)
        yield _sse_event("error", {"message": error_text})
    finally:
        SSE_ACTIVE_STREAMS.dec()
        # 阶段二：新开短事务落库助手回复；CancelledError 下必须用 shield 避免写库被二次取消
        assistant_msg_id = generate_id()
        reply_content = "".join(collected)
        reply_interrupted = interrupted

        async def _persist_reply() -> None:
            try:
                async with session_factory() as db:
                    repo = ChatRepository(db)
                    await repo.create_message(
                        ChatMessage(
                            id=assistant_msg_id,
                            session_id=active_session_id,
                            role="assistant",
                            content=reply_content,
                            interrupted=reply_interrupted,
                        )
                    )
                    await repo.touch_session(active_session_id)
                    await db.commit()
            except Exception as exc:
                logger.error("sse_persist_reply_failed", error=str(exc))

        if reply_interrupted:
            persist_task = asyncio.create_task(_persist_reply())
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(persist_task)
        else:
            await _persist_reply()

    if not interrupted and error_text is None:
        yield _sse_event(
            "done",
            {
                "session_id": str(active_session_id),
                "message_id": str(assistant_msg_id),
                "interrupted": False,
            },
        )
