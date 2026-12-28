"""AI 对话路由：SSE 流式对话（含断连取消）、会话列表、历史消息与反馈接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    get_current_user,
    get_db,
    get_llm_client,
    get_session_factory,
    limit_chat,
)
from app.clients.llm_client import LLMClient
from app.models.user import User
from app.schemas.chat import (
    ChatFeedbackData,
    ChatFeedbackRequest,
    ChatMessageItem,
    ChatSessionItem,
    ChatStreamRequest,
)
from app.schemas.common import ApiResponse, PageData, ok
from app.services.chat_service import ChatService, stream_chat_events
from app.services.common import parse_snowflake_id

router = APIRouter(prefix="/api/chat", tags=["AI 对话"])


@router.post("/stream", dependencies=[Depends(limit_chat)])
async def chat_stream(
    body: ChatStreamRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    llm_client: LLMClient = Depends(get_llm_client),
):
    sid = parse_snowflake_id(body.session_id, "session_id") if body.session_id else None
    # 先校验会话归属（若传了 session_id），以便越权或不存在能返回标准 403/404 JSON
    if sid is not None:
        async with session_factory() as db:
            await ChatService(db).list_messages(current_user.id, sid, 1, 1)

    gen = stream_chat_events(
        session_factory=session_factory,
        llm_client=llm_client,
        user_id=current_user.id,
        user_message=body.message,
        session_id=sid,
        is_disconnected=request.is_disconnected,
    )
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/sessions", response_model=ApiResponse[PageData[ChatSessionItem]])
async def list_sessions(
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    items, total = await ChatService(db).list_sessions(current_user.id, page_num, page_size)
    return ok(PageData(items=[ChatSessionItem.model_validate(s) for s in items], total=total))


@router.get(
    "/sessions/{session_id}/messages",
    response_model=ApiResponse[PageData[ChatMessageItem]],
)
async def list_session_messages(
    session_id: str = Path(...),
    page_num: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sid = parse_snowflake_id(session_id, "session_id")
    items, total = await ChatService(db).list_messages(current_user.id, sid, page_num, page_size)
    return ok(PageData(items=[ChatMessageItem.model_validate(m) for m in items], total=total))


@router.post("/feedback", response_model=ApiResponse[ChatFeedbackData], status_code=201)
async def submit_feedback(
    body: ChatFeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    mid = parse_snowflake_id(body.message_id, "message_id")
    fb = await ChatService(db).submit_feedback(
        user_id=current_user.id,
        message_id=mid,
        rating=body.rating,
        reason=body.reason,
        comment=body.comment,
    )
    return ok(ChatFeedbackData.model_validate(fb))
