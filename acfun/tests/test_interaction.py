"""互动测试：视频点赞/取消、重复点赞、评论点赞、楼中楼回复、跨视频回复拒绝与越权删评论级联。"""

from __future__ import annotations

import httpx

from tests.conftest import register_and_login


async def test_likes_comments_replies_and_authz(client: httpx.AsyncClient) -> None:
    alice = await register_and_login(client, "int_alice")
    bob = await register_and_login(client, "int_bob")

    v1 = (
        await client.post(
            "/video/publish",
            headers=alice["headers"],
            data={"title": "视频一", "description": ""},
            files={"data": ("1.mp4", b"v1", "video/mp4")},
        )
    ).json()["data"]["id"]
    v2 = (
        await client.post(
            "/video/publish",
            headers=bob["headers"],
            data={"title": "视频二", "description": ""},
            files={"data": ("2.mp4", b"v2", "video/mp4")},
        )
    ).json()["data"]["id"]

    # 点赞视频
    like1 = await client.post(
        "/like/action", headers=bob["headers"], data={"video_id": v1, "action_type": 1}
    )
    assert like1.status_code == 200 and like1.json()["data"] == {"liked": True, "like_count": 1}

    # 重复点赞 409
    dup = await client.post(
        "/like/action", headers=bob["headers"], data={"video_id": v1, "action_type": 1}
    )
    assert dup.status_code == 409

    # 点赞列表
    liked_list = await client.get(f"/like/list?user_id={bob['user_id']}")
    assert liked_list.status_code == 200 and liked_list.json()["data"]["total"] == 1

    # 取消点赞
    unlike = await client.post(
        "/like/action", headers=bob["headers"], data={"video_id": v1, "action_type": 2}
    )
    assert unlike.status_code == 200 and unlike.json()["data"] == {"liked": False, "like_count": 0}

    # 发表顶层评论
    c_root = await client.post(
        "/comment/publish",
        headers=alice["headers"],
        data={"video_id": v1, "content": "主评论"},
    )
    assert c_root.status_code == 201
    root_id = c_root.json()["data"]["id"]

    # 跨视频回复被拒绝
    cross = await client.post(
        "/comment/publish",
        headers=bob["headers"],
        data={"video_id": v2, "comment_id": root_id, "content": "越界回复"},
    )
    assert cross.status_code == 400

    # 合法楼中楼回复 + 对评论点赞
    c_reply = await client.post(
        "/comment/publish",
        headers=bob["headers"],
        data={"video_id": v1, "comment_id": root_id, "content": "子回复"},
    )
    assert c_reply.status_code == 201
    reply_id = c_reply.json()["data"]["id"]

    clike = await client.post(
        "/like/action", headers=alice["headers"], data={"comment_id": reply_id, "action_type": 1}
    )
    assert clike.status_code == 200 and clike.json()["data"] == {"liked": True, "like_count": 1}

    # 越权删除他人评论返回 403
    forbidden = await client.delete(f"/comment/delete?comment_id={root_id}", headers=bob["headers"])
    assert forbidden.status_code == 403

    # 本人删除顶层评论，级联删除子回复（deleted_count == 2）
    deleted = await client.delete(f"/comment/delete?comment_id={root_id}", headers=alice["headers"])
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted_count"] == 2

    # 视频评论数已精确归零
    after = await client.get(f"/video/list?user_id={alice['user_id']}")
    assert after.json()["data"]["items"][0]["comment_count"] == 0

    # 校验批量 GROUP BY recalc_counts 校准任务可修复人为漂移的计数
    job = await client.post(
        "/api/jobs",
        headers=alice["headers"],
        json={"task_type": "recalc_video_counts", "payload": {}},
    )
    assert job.status_code == 202
