"""异步任务队列客户端：支持 arq（独立 Worker）与 inline（单测/无 Worker 快捷模式）。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from arq.connections import ArqRedis

from app.core.logging import get_logger

logger = get_logger("queue_client")

InlineRunner = Callable[[int, str, dict[str, Any]], Awaitable[None]]


class QueueClient:
    """统一任务入队封装。"""

    def __init__(
        self,
        mode: str,
        arq_pool: ArqRedis | None = None,
        inline_runner: InlineRunner | None = None,
    ) -> None:
        self.mode = mode
        self.arq_pool = arq_pool
        self.inline_runner = inline_runner

    async def enqueue(self, job_id: int, task_type: str, payload: dict[str, Any]) -> None:
        if self.mode == "arq" and self.arq_pool is not None:
            await self.arq_pool.enqueue_job("run_acfun_job", job_id, task_type, payload)
            logger.info("job_enqueued_arq", job_id=str(job_id), task_type=task_type)
            return

        if self.inline_runner is not None:
            # 保持对 task 的引用交给事件循环调度，不阻塞当前 202 响应
            asyncio.create_task(self.inline_runner(job_id, task_type, payload))
            logger.info("job_enqueued_inline", job_id=str(job_id), task_type=task_type)
            return

        raise RuntimeError("QueueClient 未配置 arq_pool 或 inline_runner")
