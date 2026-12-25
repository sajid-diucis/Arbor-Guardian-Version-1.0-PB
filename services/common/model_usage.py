"""Token-usage recording and Redis answer reuse for post-alert model calls.

P1/P2 acute events never reach this module: callers are post-alert agents only.
Every model call (real, cached, or template) appends one JSONL record with the
input, output, token counts, latency, and whether a real model ran.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_USAGE_LOG_PATH = "data/token_usage.jsonl"
DEFAULT_ANSWER_TTL_S = 24 * 3600
CACHE_NAMESPACE = "arbor:model_answer"


def usage_log_path() -> Path:
    return Path(os.getenv("TOKEN_USAGE_LOG_PATH", DEFAULT_USAGE_LOG_PATH))


def estimate_tokens(text: str) -> int:
    # Heuristic when the server omits usage: ~4 characters per token.
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def evidence_digest(evidence: Any) -> str:
    canonical = json.dumps(evidence, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def answer_cache_key(evidence: Any, prompt_version: str, model: str) -> str:
    material = f"{evidence_digest(evidence)}|{prompt_version}|{model}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"{CACHE_NAMESPACE}:{digest}"


class TokenUsageRecorder:
    def __init__(self, log_path: str | Path | None = None) -> None:
        self.log_path = Path(log_path) if log_path is not None else usage_log_path()

    def record(
        self,
        *,
        service: str,
        model: str,
        prompt_version: str,
        evidence: Any,
        input_text: str,
        output_text: str,
        latency_ms: float,
        template_used: bool,
        cache_hit: bool = False,
        real_model_ran: bool = False,
        reused_tokens: int = 0,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error: str = "",
    ) -> dict[str, Any]:
        entry = {
            "ts": datetime.now(UTC).isoformat(),
            "service": service,
            "model": model,
            "prompt_version": prompt_version,
            "evidence_sha256": evidence_digest(evidence),
            "input": input_text,
            "output": output_text,
            "input_tokens": (
                input_tokens if input_tokens is not None else estimate_tokens(input_text)
            ),
            "output_tokens": (
                output_tokens if output_tokens is not None else estimate_tokens(output_text)
            ),
            "reused_tokens": reused_tokens,
            "latency_ms": round(latency_ms, 3),
            "template_used": template_used,
            "cache_hit": cache_hit,
            "real_model_ran": real_model_ran,
            "error": error,
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry


class AnswerCache:
    """Redis answer reuse keyed by (evidence, prompt version, model); fail-open."""

    def __init__(
        self,
        redis: Any,
        *,
        ttl_s: int = DEFAULT_ANSWER_TTL_S,
        namespace: str = CACHE_NAMESPACE,
    ) -> None:
        self.redis = redis
        self.ttl_s = ttl_s
        self.namespace = namespace

    def key(self, evidence: Any, prompt_version: str, model: str) -> str:
        material = f"{evidence_digest(evidence)}|{prompt_version}|{model}"
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
        return f"{self.namespace}:{digest}"

    async def get(self, evidence: Any, prompt_version: str, model: str) -> dict[str, Any] | None:
        try:
            raw = await self.redis.get(self.key(evidence, prompt_version, model))
        except Exception:
            return None
        if raw is None:
            return None
        try:
            cached = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None
        if not isinstance(cached, dict) or not isinstance(cached.get("answer"), str):
            return None
        return cached

    async def put(
        self,
        evidence: Any,
        prompt_version: str,
        model: str,
        *,
        answer: str,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        payload = json.dumps(
            {
                "answer": answer,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "model": model,
                "prompt_version": prompt_version,
                "evidence_sha256": evidence_digest(evidence),
                "saved_at": datetime.now(UTC).isoformat(),
            },
            ensure_ascii=False,
        )
        try:
            await self.redis.set(self.key(evidence, prompt_version, model), payload, ex=self.ttl_s)
        except Exception:
            return


@dataclass(frozen=True)
class ModelCallResult:
    output: str
    cache_hit: bool
    input_tokens: int
    output_tokens: int
    reused_tokens: int
    latency_ms: float
    real_model_ran: bool


async def run_cached_model_call(
    *,
    service: str,
    model: str,
    prompt_version: str,
    evidence: Any,
    input_text: str,
    call: Callable[[], Awaitable[tuple[str, dict[str, Any] | None]]],
    recorder: TokenUsageRecorder,
    cache: AnswerCache | None = None,
) -> ModelCallResult:
    started = time.monotonic()
    if cache is not None:
        cached = await cache.get(evidence, prompt_version, model)
        if cached is not None:
            input_tokens = int(cached.get("input_tokens", 0))
            output_tokens = int(cached.get("output_tokens", 0))
            latency_ms = (time.monotonic() - started) * 1000.0
            recorder.record(
                service=service,
                model=model,
                prompt_version=prompt_version,
                evidence=evidence,
                input_text=input_text,
                output_text=cached["answer"],
                latency_ms=latency_ms,
                template_used=False,
                cache_hit=True,
                real_model_ran=False,
                reused_tokens=input_tokens + output_tokens,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            return ModelCallResult(
                output=cached["answer"],
                cache_hit=True,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reused_tokens=input_tokens + output_tokens,
                latency_ms=latency_ms,
                real_model_ran=False,
            )

    output, usage = await call()
    latency_ms = (time.monotonic() - started) * 1000.0
    input_tokens = estimate_tokens(input_text)
    output_tokens = estimate_tokens(output)
    if isinstance(usage, dict):
        input_tokens = int(usage.get("prompt_tokens", input_tokens))
        output_tokens = int(usage.get("completion_tokens", output_tokens))
    recorder.record(
        service=service,
        model=model,
        prompt_version=prompt_version,
        evidence=evidence,
        input_text=input_text,
        output_text=output,
        latency_ms=latency_ms,
        template_used=False,
        cache_hit=False,
        real_model_ran=True,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    if cache is not None:
        await cache.put(
            evidence,
            prompt_version,
            model,
            answer=output,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
    return ModelCallResult(
        output=output,
        cache_hit=False,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reused_tokens=0,
        latency_ms=latency_ms,
        real_model_ran=True,
    )
