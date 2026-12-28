"""LLM 流式对话客户端：支持 OpenAI 兼容 SSE 接口，未配置 Key 时回落本地模拟逐字流。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import Settings
from app.core.exceptions import UpstreamError
from app.core.logging import get_logger

logger = get_logger("llm_client")

_SYSTEM_PROMPT = (
    "你是 AcFun 番剧小助手，语气温柔简洁，负责根据用户问题推荐番剧、解释剧情梗概或聊聊观看体验。"
)


class LLMClient:
    """OpenAI 兼容流式客户端 + 离线模拟逐字吐字回退。"""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http_client = http_client

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        mock_delay_seconds: float = 0.05,
    ) -> AsyncIterator[str]:
        if not self.settings.llm_enabled:
            async for chunk in self._stream_mock(messages, delay=mock_delay_seconds):
                yield chunk
            return

        endpoint = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.settings.llm_model,
            "messages": [{"role": "system", "content": _SYSTEM_PROMPT}, *messages],
            "stream": True,
        }

        try:
            async with self.http_client.stream(
                "POST",
                endpoint,
                headers=headers,
                json=payload,
                timeout=self.settings.llm_timeout_seconds,
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", errors="ignore")[:300]
                    raise UpstreamError(f"LLM 上游返回 HTTP {response.status_code}: {body}")
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        parsed = json.loads(raw)
                        delta = parsed["choices"][0]["delta"].get("content")
                        if delta:
                            yield delta
                    except (KeyError, IndexError, json.JSONDecodeError):
                        continue
        except httpx.TimeoutException as exc:
            logger.warning("llm_stream_timeout", error=str(exc))
            raise UpstreamError("LLM 请求超时") from exc
        except httpx.TransportError as exc:
            logger.warning("llm_stream_transport_error", error=str(exc))
            raise UpstreamError("LLM 网络连接异常") from exc

    async def _stream_mock(
        self, messages: list[dict[str, str]], *, delay: float
    ) -> AsyncIterator[str]:
        user_query = messages[-1]["content"] if messages else "番剧"
        reply = (
            f"【模拟流式助手】收到你的问题：「{user_query[:40]}」。"
            "推荐你看看《葬送的芙莉莲》与《孤单摇滚！》，"
            "前者节奏温柔治愈、作画细腻，后者轻松搞笑又热血，非常适合放松追番。"
            "（提示：配置 LLM_BASE_URL 与 LLM_API_KEY 后即可切换为真实 OpenAI 兼容流式模型。）"
        )
        # 按小切片逐字吐出，便于 curl 中途 Ctrl+C 观察取消行为
        chunk_size = 2
        for idx in range(0, len(reply), chunk_size):
            yield reply[idx : idx + chunk_size]
            await asyncio.sleep(delay)
