"""WebSocket 实时聊天鉴权、广播与 PG 持久化测试。"""

from __future__ import annotations

import json


def test_ws_chat_broadcast_and_history(ws_sync_client) -> None:
    reg = ws_sync_client.post(
        "/user/register", data={"username": "ws_user", "password": "secret123"}
    )
    assert reg.status_code == 201
    login = ws_sync_client.post(
        "/user/login", data={"username": "ws_user", "password": "secret123"}
    )
    token = login.json()["data"]["access_token"]
    headers = {"Access-Token": token}

    with ws_sync_client.websocket_connect(f"/ws/chat?room_id=anime&token={token}") as ws:
        init_msg = json.loads(ws.receive_text())
        assert init_msg["type"] == "history"

        ws.send_text("今晚追新番！")
        broadcast = json.loads(ws.receive_text())
        assert broadcast["type"] == "message"
        assert broadcast["content"] == "今晚追新番！"

    hist = ws_sync_client.get("/api/ws/rooms/anime/messages", headers=headers)
    assert hist.status_code == 200
    assert hist.json()["data"]["total"] == 1
    assert hist.json()["data"]["items"][0]["content"] == "今晚追新番！"
