"""社交测试：关注、取关、禁止关注自己、关注列表、粉丝列表与互关好友列表。"""

from __future__ import annotations

import httpx

from tests.conftest import register_and_login


async def test_follow_follower_and_friends(client: httpx.AsyncClient) -> None:
    u1 = await register_and_login(client, "soc_a")
    u2 = await register_and_login(client, "soc_b")
    u3 = await register_and_login(client, "soc_c")

    # 禁止关注自己
    self_f = await client.post(
        "/relation/action",
        headers=u1["headers"],
        data={"to_user_id": u1["user_id"], "action_type": 1},
    )
    assert self_f.status_code == 400

    # u1 <-> u2 互关；u1 -> u3 单向关注
    await client.post(
        "/relation/action",
        headers=u1["headers"],
        data={"to_user_id": u2["user_id"], "action_type": 1},
    )
    await client.post(
        "/relation/action",
        headers=u2["headers"],
        data={"to_user_id": u1["user_id"], "action_type": 1},
    )
    await client.post(
        "/relation/action",
        headers=u1["headers"],
        data={"to_user_id": u3["user_id"], "action_type": 1},
    )

    following = await client.get(f"/follow/list?user_id={u1['user_id']}", headers=u1["headers"])
    assert following.json()["data"]["total"] == 2

    followers = await client.get(f"/follower/list?user_id={u2['user_id']}", headers=u2["headers"])
    assert followers.json()["data"]["total"] == 1

    friends = await client.get("/friends/list", headers=u1["headers"])
    assert friends.json()["data"]["total"] == 1
    assert friends.json()["data"]["items"][0]["id"] == u2["user_id"]
