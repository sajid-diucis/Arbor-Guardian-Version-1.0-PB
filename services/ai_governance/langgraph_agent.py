from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

ALLOWED_SEVERITIES = {"P4"}


class SecurityViolationError(RuntimeError):
    pass


@dataclass(frozen=True)
class WellnessDigest:
    patient_id: str
    severity: str
    digest_type: str
    text_en: str
    text_bn: str
    policy_hash: str
    provenance: str = "DETERMINISTIC_EDGE_GATE"


def ensure_allowable_severity(severity: str) -> None:
    if severity not in ALLOWED_SEVERITIES:
        raise SecurityViolationError("P1/P2 acute events must never enter LangGraph or vLLM")


def _build_graph() -> Any:
    from langgraph.graph import END, StateGraph

    graph = StateGraph(dict)  # type: ignore[type-var]

    def digest_node(state: dict[str, Any]) -> dict[str, Any]:
        state["brief_en"] = state.get("text_en", "")
        state["brief_bn"] = state.get("text_bn", "")
        return state

    graph.add_node("digest", digest_node)  # type: ignore[type-var]
    graph.set_entry_point("digest")
    graph.add_edge("digest", END)
    return graph.compile()


def local_fallback(digest: WellnessDigest) -> dict[str, Any]:
    return {
        "brief_en": digest.text_en,
        "brief_bn": digest.text_bn,
        "model_id": "local-deterministic-template",
        "ai_generated": True,
        "non_diagnostic_disclaimer": True,
    }


async def invoke_regional_vllm(
    digest: WellnessDigest, vllm_base_url: str, model: str
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{vllm_base_url.rstrip('/')}/v1/chat/completions",
            json={
                "model": model,
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Summarize this non-urgent wellness digest in plain language. "
                            f"Event: {digest.digest_type}. Context: {digest.text_en}"
                        ),
                    }
                ],
                "temperature": 0.0,
            },
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
    return {
        "brief_en": content,
        "brief_bn": digest.text_bn,
        "model_id": model,
        "ai_generated": True,
        "non_diagnostic_disclaimer": True,
    }


async def run_wellness_digest(
    digest: WellnessDigest,
    *,
    vllm_base_url: str = "",
    vllm_model: str = "arbor-wellness-v1",
    vllm_mode: str = "LOCAL_FALLBACK",
) -> dict[str, Any]:
    ensure_allowable_severity(digest.severity)
    if vllm_base_url and vllm_mode != "LOCAL_FALLBACK":
        return await invoke_regional_vllm(digest, vllm_base_url, vllm_model)
    return local_fallback(digest)
