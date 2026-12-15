from __future__ import annotations

import httpx

from app.models import CRITICAL_SEVERITIES, TelemetryEvent

ARTICLE_50_LABEL = (
    "AI-generated content per EU AI Act Article 50. "
    "This is a non-diagnostic general wellness summary, not medical advice."
)


class CriticalPathViolation(RuntimeError):
    pass


async def summarize_wellness(
    event: TelemetryEvent, *, vllm_base_url: str = "", model: str = "arbor-wellness-v1"
) -> str:
    if event.severity in CRITICAL_SEVERITIES:
        raise CriticalPathViolation("P1/P2 acute events must never touch an LLM")

    if vllm_base_url:
        prompt = (
            "Produce a short, non-diagnostic wellness summary for the following event. "
            "Do not diagnose or prescribe. "
            f"Event: {event.event_type}, severity {event.severity.value}."
        )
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
            text = response.json()["choices"][0]["message"]["content"]
    else:
        text = (
            f"Event {event.event_id} ({event.event_type}, {event.severity.value}) recorded. "
            "General wellness note; no diagnosis or treatment advice."
        )

    return f"[EU AI Act Art. 50 disclosure] {text}"
