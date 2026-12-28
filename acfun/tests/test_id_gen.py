"""雪花 ID 生成器单元测试。"""

from __future__ import annotations

import pytest

from app.core.exceptions import ClockRollbackError
from app.core.id_gen import DEFAULT_EPOCH_MS, SnowflakeGenerator


def test_snowflake_unique_and_monotonic() -> None:
    gen = SnowflakeGenerator(worker_id=3)
    ids = [gen.next_id() for _ in range(5000)]
    assert len(set(ids)) == len(ids)
    assert ids == sorted(ids)
    assert all(i > 0 for i in ids)


def test_snowflake_rejects_large_clock_rollback() -> None:
    now = [DEFAULT_EPOCH_MS + 10_000]
    gen = SnowflakeGenerator(worker_id=1, clock_ms=lambda: now[0])
    first = gen.next_id()
    assert first > 0
    now[0] -= 50  # 回拨 50ms > MAX_BACKWARD_MS(5ms)
    with pytest.raises(ClockRollbackError):
        gen.next_id()


def test_snowflake_invalid_worker_id() -> None:
    with pytest.raises(ValueError):
        SnowflakeGenerator(worker_id=2048)
