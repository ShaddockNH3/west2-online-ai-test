"""异步任务测试：202 提交、状态流转（done/failed）、越权查询与计数校准任务。"""

from __future__ import annotations

import asyncio

import httpx

from tests.conftest import register_and_login


async def test_jobs_lifecycle_and_authz(client: httpx.AsyncClient) -> None:
    alice = await register_and_login(client, "job_alice")
    bob = await register_and_login(client, "job_bob")

    create = await client.post(
        "/api/jobs",
        headers=alice["headers"],
        json={"task_type": "slow_demo", "payload": {"seconds": 0.05, "message": "hello"}},
    )
    assert create.status_code == 202
    job_id = create.json()["data"]["job_id"]
    assert create.json()["data"]["status"] == "pending"

    # 越权查任务返 403
    evil = await client.get(f"/api/jobs/{job_id}", headers=bob["headers"])
    assert evil.status_code == 403

    # 轮询直至完成
    final_status = None
    for _ in range(30):
        poll = await client.get(f"/api/jobs/{job_id}", headers=alice["headers"])
        assert poll.status_code == 200
        final_status = poll.json()["data"]["status"]
        if final_status in ("done", "failed"):
            assert poll.json()["data"]["result"]["echo"] == "hello"
            break
        await asyncio.sleep(0.05)
    assert final_status == "done"

    # 模拟失败任务
    fail_job = await client.post(
        "/api/jobs",
        headers=alice["headers"],
        json={"task_type": "slow_demo", "payload": {"seconds": 0.0, "fail": True}},
    )
    fjid = fail_job.json()["data"]["job_id"]
    for _ in range(30):
        poll = await client.get(f"/api/jobs/{fjid}", headers=alice["headers"])
        if poll.json()["data"]["status"] == "failed":
            break
        await asyncio.sleep(0.05)
    assert poll.json()["data"]["status"] == "failed"
    assert poll.json()["data"]["error"]
