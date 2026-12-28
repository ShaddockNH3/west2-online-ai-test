"""雪花 ID（Snowflake）生成器：64-bit 有符号 BIGINT，趋势递增且含时钟回拨保护。

位分配：
- 1 bit: 符号位（固定 0，保证正整数）
- 41 bit: 毫秒时间戳（Epoch = 2026-01-01 00:00:00 UTC，可用约 69 年）
- 10 bit: 节点 worker_id（0~1023）
- 12 bit: 同毫秒序列号（0~4095）
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.core.exceptions import ClockRollbackError

DEFAULT_EPOCH_MS = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
WORKER_ID_BITS = 10
SEQUENCE_BITS = 12
MAX_WORKER_ID = (1 << WORKER_ID_BITS) - 1
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1
WORKER_ID_SHIFT = SEQUENCE_BITS
TIMESTAMP_SHIFT = SEQUENCE_BITS + WORKER_ID_BITS
MAX_BACKWARD_MS = 5


class SnowflakeGenerator:
    """线程安全的 64-bit 雪花 ID 生成器。"""

    def __init__(
        self,
        worker_id: int = 1,
        epoch_ms: int = DEFAULT_EPOCH_MS,
        clock_ms: Callable[[], int] | None = None,
    ) -> None:
        if not 0 <= worker_id <= MAX_WORKER_ID:
            raise ValueError(f"worker_id 必须在 0~{MAX_WORKER_ID} 之间")
        self.worker_id = worker_id
        self.epoch_ms = epoch_ms
        self._clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self._lock = threading.Lock()
        self._last_ts = -1
        self._sequence = 0

    def next_id(self) -> int:
        """生成下一个唯一雪花 ID。"""
        with self._lock:
            now = self._clock_ms()
            if now < self._last_ts:
                diff = self._last_ts - now
                if diff <= MAX_BACKWARD_MS:
                    # 轻微回拨时短暂自旋追平
                    while now < self._last_ts:
                        time.sleep(0.001)
                        now = self._clock_ms()
                else:
                    raise ClockRollbackError(f"系统时钟回拨 {diff}ms，拒绝发号")

            if now == self._last_ts:
                self._sequence = (self._sequence + 1) & MAX_SEQUENCE
                if self._sequence == 0:
                    while now <= self._last_ts:
                        now = self._clock_ms()
            else:
                self._sequence = 0

            self._last_ts = now
            return (
                ((now - self.epoch_ms) << TIMESTAMP_SHIFT)
                | (self.worker_id << WORKER_ID_SHIFT)
                | self._sequence
            )


_default_generator: SnowflakeGenerator | None = None


def init_id_generator(worker_id: int) -> SnowflakeGenerator:
    """初始化全局雪花 ID 生成器。"""
    global _default_generator
    _default_generator = SnowflakeGenerator(worker_id=worker_id)
    return _default_generator


def generate_id() -> int:
    """使用全局生成器获取一个雪花 ID。"""
    global _default_generator
    if _default_generator is None:
        _default_generator = SnowflakeGenerator(worker_id=1)
    return _default_generator.next_id()
