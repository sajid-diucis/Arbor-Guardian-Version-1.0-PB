from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_TEMPERATURE = 0.1
DEFAULT_MAX_TOKENS = 512
DEFAULT_TIMEOUT_S = 2.0


class VLLMError(RuntimeError):
    pass


class CircuitBreaker:
    """Fail-closed half-open breaker: repeated failures open the circuit."""

    def __init__(self, failure_threshold: int = 3, cooldown_s: float = 10.0) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_s = cooldown_s
        self._consecutive_failures = 0
        self._open_until = 0.0

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._open_until = 0.0

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.failure_threshold:
            self._open_until = time.monotonic() + self.cooldown_s

    @property
    def is_open(self) -> bool:
        if self._open_until <= 0.0:
            return False
        if time.monotonic() >= self._open_until:
            self._open_until = 0.0
            self._consecutive_failures = 0
            return False
        return True


@dataclass(frozen=True)
class VLLMClientConfig:
    base_url: str
    model: str
    timeout_s: float = DEFAULT_TIMEOUT_S
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    api_key: str | None = None


class VLLMClient:
    def __init__(
        self,
        config: VLLMClientConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self._breaker = CircuitBreaker()
        self._client = httpx.AsyncClient(
            base_url=config.base_url, timeout=config.timeout_s, transport=transport
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> VLLMClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def generate(self, prompt: str, json_schema: dict[str, Any]) -> dict[str, Any]:
        if self._breaker.is_open:
            raise VLLMError("circuit_open")
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You format non-diagnostic wellness context for caregivers. "
                        "Never diagnose, prescribe, or set thresholds."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "brief", "strict": True, "schema": json_schema},
            },
        }
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        try:
            response = await asyncio.wait_for(
                self._client.post("/v1/chat/completions", json=payload, headers=headers),
                timeout=self.config.timeout_s,
            )
        except (TimeoutError, httpx.HTTPError) as exc:
            self._breaker.record_failure()
            raise VLLMError(f"vllm_unreachable: {type(exc).__name__}") from exc

        if response.status_code != 200:
            self._breaker.record_failure()
            raise VLLMError(f"vllm_http_{response.status_code}")

        try:
            content = response.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content) if isinstance(content, str) else content
            self._breaker.record_success()
            return parsed
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            self._breaker.record_failure()
            raise VLLMError("vllm_bad_payload") from exc
