from __future__ import annotations

import json
import time
from typing import Any

import httpx

from app.models import CRITICAL_SEVERITIES, TelemetryEvent
from services.common.model_usage import (
    AnswerCache,
    TokenUsageRecorder,
    run_cached_model_call,
)

ARTICLE_50_LABEL = (
    "AI-generated content per EU AI Act Article 50. "
    "This is a non-diagnostic general wellness summary, not medical advice."
)
WELLNESS_PROMPT_VERSION = "wellness-summary-v1"
TEMPLATE_MODEL_ID = "fixed-wellness-template"


class CriticalPathViolation(RuntimeError):
    pass


async def summarize_wellness(
    event: TelemetryEvent,
    *,
    vllm_base_url: str = "",
    model: str = "arbor-wellness-v1",
    usage: TokenUsageRecorder | None = None,
    cache: AnswerCache | None = None,
) -> str:
    if event.severity in CRITICAL_SEVERITIES:
        raise CriticalPathViolation("P1/P2 acute events must never touch an LLM")

    recorder = usage if usage is not None else TokenUsageRecorder()
    evidence = {"event_type": event.event_type, "severity": event.severity.value}
    if vllm_base_url:
        prompt = (
            "Produce a short, non-diagnostic wellness summary for the following event. "
            "Do not diagnose or prescribe. "
            f"Event: {event.event_type}, severity {event.severity.value}."
        )

        async def _call() -> tuple[str, dict[str, Any] | None]:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{vllm_base_url.rstrip('/')}/v1/chat/completions",
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.0,
                    },
                )
                response.raise_for_status()
                body = response.json()
                content = str(body["choices"][0]["message"]["content"])
                usage_block = body.get("usage")
                return content, usage_block if isinstance(usage_block, dict) else None

        outcome = await run_cached_model_call(
            service="app_wellness",
            model=model,
            prompt_version=WELLNESS_PROMPT_VERSION,
            evidence=evidence,
            input_text=prompt,
            call=_call,
            recorder=recorder,
            cache=cache,
        )
        text = outcome.output
    else:
        started = time.monotonic()
        text = (
            f"Event {event.event_id} ({event.event_type}, {event.severity.value}) recorded. "
            "General wellness note; no diagnosis or treatment advice."
        )
        recorder.record(
            service="app_wellness",
            model=TEMPLATE_MODEL_ID,
            prompt_version=WELLNESS_PROMPT_VERSION,
            evidence=evidence,
            input_text=json.dumps(evidence, ensure_ascii=False),
            output_text=text,
            latency_ms=(time.monotonic() - started) * 1000.0,
            template_used=True,
        )

    return f"[EU AI Act Art. 50 disclosure] {text}"
