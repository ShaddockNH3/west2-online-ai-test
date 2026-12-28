"""视频投稿、鉴权、分页、AND 条件搜索、游标视频流与分片上传测试。"""

from __future__ import annotations

import httpx

from tests.conftest import register_and_login


async def test_video_publish_search_and_feed(client: httpx.AsyncClient) -> None:
    # 未登录投稿返回 401
    unauth = await client.post(
        "/video/publish",
        data={"title": "未登录", "description": "desc"},
        files={"data": ("demo.mp4", b"video-bytes", "video/mp4")},
    )
    assert unauth.status_code == 401

    alice = await register_and_login(client, "creator_a")
    bob = await register_and_login(client, "creator_b")

    v1 = await client.post(
        "/video/publish",
        headers=alice["headers"],
        data={"title": "葬送的芙莉莲剪辑", "description": "治愈番剧"},
        files={"data": ("frieren.mp4", b"fake-mp4-1", "video/mp4")},
    )
    assert v1.status_code == 201
    assert isinstance(v1.json()["data"]["id"], str)

    v2 = await client.post(
        "/video/publish",
        headers=bob["headers"],
        data={"title": "芙莉莲混剪", "description": "热血"},
        files={"data": ("bob.mp4", b"fake-mp4-2", "video/mp4")},
    )
    assert v2.status_code == 201

    # 发布列表分页
    lst = await client.get(f"/video/list?user_id={alice['user_id']}&page_num=1&page_size=10")
    assert lst.status_code == 200
    assert lst.json()["data"]["total"] == 1

    # 搜索多条件 AND：keywords=芙莉莲 & username=creator_a 只能命中 v1
    s1 = await client.post(
        "/video/search",
        data={"keywords": "芙莉莲", "username": "creator_a", "page_num": 1, "page_size": 10},
    )
    assert s1.status_code == 200
    assert s1.json()["data"]["total"] == 1
    assert s1.json()["data"]["items"][0]["id"] == v1.json()["data"]["id"]

    # 搜索日期范围含当天（to_date=2026-12-28 需兼容任意执行日期）
    today = v1.json()["data"]["created_at"][:10]
    s2 = await client.post(
        "/video/search",
        data={"keywords": "芙莉莲", "from_date": today, "to_date": today},
    )
    assert s2.status_code == 200
    assert s2.json()["data"]["total"] == 2

    # 游标视频流
    feed = await client.get("/video/feed?limit=1")
    assert feed.status_code == 200
    assert len(feed.json()["data"]["items"]) == 1
    assert feed.json()["data"]["next_time"] is not None


async def test_multipart_upload_flow(client: httpx.AsyncClient) -> None:
    user = await register_and_login(client, "uploader")
    other = await register_and_login(client, "intruder")

    part1 = b"hello-part-1-"
    part2 = b"world-part-2!"
    total = len(part1) + len(part2)

    init = await client.post(
        "/video/upload/init",
        headers=user["headers"],
        json={
            "title": "分片上传测试",
            "description": "multipart demo",
            "filename": "chunked.mp4",
            "total_size": total,
        },
    )
    assert init.status_code == 201
    upload_id = init.json()["data"]["upload_id"]

    # 越权上传分片返回 403
    bad_owner = await client.put(
        f"/video/upload/{upload_id}/parts/1",
        headers=other["headers"],
        content=part1,
    )
    assert bad_owner.status_code == 403

    r1 = await client.put(
        f"/video/upload/{upload_id}/parts/1", headers=user["headers"], content=part1
    )
    r2 = await client.put(
        f"/video/upload/{upload_id}/parts/2", headers=user["headers"], content=part2
    )
    assert r1.status_code == 200 and r2.status_code == 200

    done = await client.post(f"/video/upload/{upload_id}/complete", headers=user["headers"])
    assert done.status_code == 200
    assert done.json()["data"]["video_url"].endswith(".mp4")


def test_local_storage_blocks_prefix_collision_traversal(tmp_path) -> None:
    import pytest

    from app.clients.storage_client import LocalStorageClient
    from app.core.exceptions import BadRequestError

    storage = LocalStorageClient(tmp_path / "uploads")
    with pytest.raises(BadRequestError):
        storage._safe_path("../uploads_evil/hack.mp4")
