"""排行榜缓存测试：未命中回源、命中 Redis、版本号写后失效、Redis 故障降级返回 200。"""

from __future__ import annotations

import httpx

from tests.conftest import register_and_login


class _BrokenRedis:
    async def get(self, *_args, **_kwargs):
        raise ConnectionError("Redis unavailable")

    async def set(self, *_args, **_kwargs):
        raise ConnectionError("Redis unavailable")

    async def incr(self, *_args, **_kwargs):
        raise ConnectionError("Redis unavailable")


async def test_popular_ranking_cache_and_fallback(client: httpx.AsyncClient, test_env) -> None:
    app, fake_redis, _ = test_env
    user = await register_and_login(client, "rank_user")

    v1 = (
        await client.post(
            "/video/publish",
            headers=user["headers"],
            data={"title": "冷门视频", "description": ""},
            files={"data": ("1.mp4", b"a", "video/mp4")},
        )
    ).json()["data"]["id"]
    v2 = (
        await client.post(
            "/video/publish",
            headers=user["headers"],
            data={"title": "热门视频", "description": ""},
            files={"data": ("2.mp4", b"b", "video/mp4")},
        )
    ).json()["data"]["id"]

    # 首次查询未命中缓存
    first = await client.get("/video/popular?page_num=1&page_size=10")
    assert first.status_code == 200
    assert first.json()["data"]["cache_hit"] is False

    # 第二次命中 Redis
    second = await client.get("/video/popular?page_num=1&page_size=10")
    assert second.status_code == 200
    assert second.json()["data"]["cache_hit"] is True
    assert second.json()["data"]["source"] == "redis"

    # 点赞 v2 后版本号递增，下一次查询自动失效重算且 v2 排第一
    await client.post(
        "/like/action", headers=user["headers"], data={"video_id": v2, "action_type": 1}
    )
    third = await client.get("/video/popular?page_num=1&page_size=10")
    assert third.status_code == 200
    assert third.json()["data"]["cache_hit"] is False
    assert third.json()["data"]["items"][0]["id"] == v2
    assert third.json()["data"]["items"][1]["id"] == v1

    # 模拟 Redis 挂掉：接口必须降级回源 DB 返回 200
    app.state.redis = _BrokenRedis()
    degraded = await client.get("/video/popular?page_num=1&page_size=10")
    assert degraded.status_code == 200
    assert degraded.json()["data"]["source"] == "db_fallback"
    app.state.redis = fake_redis

    # 无效取消点赞（未点赞过 v1）不应触发版本号失效，缓存应继续命中
    await client.get("/video/popular?page_num=1&page_size=10")
    await client.post(
        "/like/action", headers=user["headers"], data={"video_id": v1, "action_type": 2}
    )
    still_hit = await client.get("/video/popular?page_num=1&page_size=10")
    assert still_hit.status_code == 200
    assert still_hit.json()["data"]["cache_hit"] is True
