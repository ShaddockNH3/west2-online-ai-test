"""AI 对话 SSE、会话越权校验、断连取消与反馈接口测试。"""

from __future__ import annotations

import json

import httpx
from sqlalchemy import select

from app.models.chat import ChatMessage
from app.services.chat_service import stream_chat_events
from tests.conftest import register_and_login


async def test_chat_sse_history_authz_and_feedback(client: httpx.AsyncClient) -> None:
    alice = await register_and_login(client, "chat_alice")
    bob = await register_and_login(client, "chat_bob")

    # 发起流式对话（模拟逐字流）
    session_id = None
    assistant_msg_id = None
    deltas: list[str] = []
    async with client.stream(
        "POST",
        "/api/chat/stream",
        headers=alice["headers"],
        json={"message": "推荐一部治愈系番剧"},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        current_event = None
        async for line in resp.aiter_lines():
            if line.startswith("event:"):
                current_event = line[6:].strip()
            elif line.startswith("data:") and current_event:
                payload = json.loads(line[5:].strip())
                if current_event == "meta":
                    session_id = payload["session_id"]
                elif current_event == "delta":
                    deltas.append(payload["content"])
                elif current_event == "done":
                    assistant_msg_id = payload["message_id"]

    assert session_id is not None
    assert assistant_msg_id is not None
    assert len(deltas) > 3

    # Alice 可查自己会话与消息
    sessions = await client.get("/api/chat/sessions", headers=alice["headers"])
    assert sessions.status_code == 200 and sessions.json()["data"]["total"] == 1

    msgs = await client.get(f"/api/chat/sessions/{session_id}/messages", headers=alice["headers"])
    assert msgs.status_code == 200 and msgs.json()["data"]["total"] == 2
    user_msg_id = msgs.json()["data"]["items"][0]["id"]

    # Bob 越权查询 Alice 的会话历史返 403
    evil = await client.get(f"/api/chat/sessions/{session_id}/messages", headers=bob["headers"])
    assert evil.status_code == 403

    # 对 user 消息提交反馈被拒（400）
    bad_fb = await client.post(
        "/api/chat/feedback",
        headers=alice["headers"],
        json={"message_id": user_msg_id, "rating": "up"},
    )
    assert bad_fb.status_code == 400

    # 对 assistant 消息提交反馈成功（201）
    good_fb = await client.post(
        "/api/chat/feedback",
        headers=alice["headers"],
        json={"message_id": assistant_msg_id, "rating": "up", "comment": "推荐很准"},
    )
    assert good_fb.status_code == 201 and good_fb.json()["data"]["rating"] == "up"


async def test_sse_disconnect_stops_stream_and_marks_interrupted(
    test_env, client: httpx.AsyncClient
) -> None:
    app, _, session_factory = test_env
    alice = await register_and_login(client, "disc_alice")

    calls = 0

    async def _fake_disconnect() -> bool:
        nonlocal calls
        calls += 1
        # 吐出 2 次切片后模拟客户端断连
        return calls >= 3

    events = []
    async for raw in stream_chat_events(
        session_factory=session_factory,
        llm_client=app.state.llm_client,
        user_id=int(alice["user_id"]),
        user_message="长回复测试断连取消",
        session_id=None,
        is_disconnected=_fake_disconnect,
        mock_delay_seconds=0.0,
    ):
        events.append(raw)

    assert not any("event: done" in e for e in events)
    async with session_factory() as db:
        rows = list((await db.execute(select(ChatMessage))).scalars().all())
    assistant_rows = [r for r in rows if r.role == "assistant"]
    assert len(assistant_rows) == 1
    assert assistant_rows[0].interrupted is True
