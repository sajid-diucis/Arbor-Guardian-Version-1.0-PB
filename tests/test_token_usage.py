"""Token-usage recording, Redis answer reuse, and the token_usage report script."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "event_explanation"))

import explanation_agent as agent  # noqa: E402
from common.model_usage import (  # noqa: E402
    AnswerCache,
    TokenUsageRecorder,
    answer_cache_key,
)
from medgemma_pipeline.schemas import MedGemmaBriefRequest  # noqa: E402
from medgemma_pipeline.service import MedGemmaPipeline  # noqa: E402

RealAsyncClient = httpx.AsyncClient

LINES = [
    {
        "time": "2026-01-01T02:35:00+00:00",
        "text_en": "Left bed.",
        "text_bn": "বিছানা ছেড়েছেন।",
        "evidence": "observed",
        "source": "bed",
        "record_id": "101",
    }
]
NARRATIVE = {
    "narrative_en": "A night bed-exit was recorded and checked.",
    "narrative_bn": "রাতে বিছানা ছাড়ার ঘটনা রেকর্ড ও যাচাই করা হয়েছে।",
}


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value


class DownRedis:
    async def get(self, key: str) -> str | None:
        raise ConnectionError("redis down")

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        raise ConnectionError("redis down")


class CountingTransport(httpx.AsyncBaseTransport):
    def __init__(self, status_code: int = 200) -> None:
        self.calls = 0
        self.status_code = status_code

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.status_code != 200:
            return httpx.Response(self.status_code, json={"error": "boom"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(NARRATIVE, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 40},
            },
        )


def _patch_client(monkeypatch: pytest.MonkeyPatch, module: Any, transport: Any) -> None:
    def factory(**kwargs: Any) -> httpx.AsyncClient:
        return RealAsyncClient(transport=transport)

    monkeypatch.setattr(module.httpx, "AsyncClient", factory)


def _entries(log_path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]


async def _write(
    recorder: TokenUsageRecorder,
    cache: AnswerCache | None,
    *,
    lines: list[dict[str, Any]] | None = None,
    model: str = "google/medgemma-4b-it",
    base_url: str = "http://medgemma.local",
) -> dict[str, Any]:
    return await agent.write_narrative(
        lines if lines is not None else LINES,
        window_start="2026-01-01T02:00:00+00:00",
        window_end="2026-01-01T03:30:00+00:00",
        medgemma_base_url=base_url,
        medgemma_model=model,
        usage=recorder,
        cache=cache,
    )


async def test_real_call_recorded_then_redis_answer_reused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = CountingTransport()
    _patch_client(monkeypatch, agent, transport)
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")
    cache = AnswerCache(FakeRedis())

    first = await _write(recorder, cache)
    second = await _write(recorder, cache)

    assert first["writer"] == "medgemma"
    assert second["writer"] == "medgemma"
    assert second["narrative_en"] == first["narrative_en"]
    assert transport.calls == 1

    entries = _entries(tmp_path / "usage.jsonl")
    assert len(entries) == 2
    real, reused = entries
    assert real["real_model_ran"] is True
    assert real["template_used"] is False
    assert real["cache_hit"] is False
    assert real["input_tokens"] == 120
    assert real["output_tokens"] == 40
    assert real["reused_tokens"] == 0
    assert real["latency_ms"] >= 0.0
    assert json.loads(real["output"])["narrative_en"] == NARRATIVE["narrative_en"]
    assert "Lines:" in real["input"]
    assert reused["cache_hit"] is True
    assert reused["real_model_ran"] is False
    assert reused["template_used"] is False
    assert reused["reused_tokens"] == 160
    assert reused["evidence_sha256"] == real["evidence_sha256"]


async def test_cache_key_requires_same_evidence_version_and_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = CountingTransport()
    _patch_client(monkeypatch, agent, transport)
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")
    cache = AnswerCache(FakeRedis())

    await _write(recorder, cache)
    changed_lines = [dict(LINES[0], record_id="102")]
    await _write(recorder, cache, lines=changed_lines)
    await _write(recorder, cache, model="google/medgemma-27b-it")
    assert transport.calls == 3

    base = answer_cache_key(LINES, "v1", "model-a")
    assert base != answer_cache_key(changed_lines, "v1", "model-a")
    assert base != answer_cache_key(LINES, "v2", "model-a")
    assert base != answer_cache_key(LINES, "v1", "model-b")
    assert base == answer_cache_key(list(LINES), "v1", "model-a")


async def test_template_call_recorded_without_real_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = CountingTransport()
    _patch_client(monkeypatch, agent, transport)
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")

    result = await _write(recorder, AnswerCache(FakeRedis()), base_url="")

    assert result["writer"] == "fixed_template"
    assert transport.calls == 0
    (entry,) = _entries(tmp_path / "usage.jsonl")
    assert entry["template_used"] is True
    assert entry["real_model_ran"] is False
    assert entry["cache_hit"] is False
    assert entry["output"]


async def test_model_failure_records_template_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = CountingTransport(status_code=500)
    _patch_client(monkeypatch, agent, transport)
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")

    result = await _write(recorder, AnswerCache(FakeRedis()))

    assert result["writer"] == "fixed_template"
    (entry,) = _entries(tmp_path / "usage.jsonl")
    assert entry["template_used"] is True
    assert entry["real_model_ran"] is False
    assert entry["error"]


async def test_redis_outage_fail_open_still_calls_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = CountingTransport()
    _patch_client(monkeypatch, agent, transport)
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")
    cache = AnswerCache(DownRedis())

    first = await _write(recorder, cache)
    second = await _write(recorder, cache)

    assert first["writer"] == second["writer"] == "medgemma"
    assert transport.calls == 2
    entries = _entries(tmp_path / "usage.jsonl")
    assert all(entry["real_model_ran"] for entry in entries)


class CountingBriefClient:
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, prompt: str, json_schema: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        return {
            "summary_en": "Stable overnight pattern; keep the usual routine.",
            "summary_bn": "রাতের ধরন স্থিতিশীল; স্বাভাবিক রুটিন বজায় রাখুন।",
        }


def _brief_request() -> MedGemmaBriefRequest:
    return MedGemmaBriefRequest.model_validate(
        {
            "z_score": 1.1,
            "cusum_value": 2.0,
            "t_i95_minutes": 15.0,
            "heat_tier": "P4_HEAT_DIGEST",
            "locale": "en",
            "consent_status": "ACTIVE",
            "correlation_id": "corr-1",
        }
    )


async def test_medgemma_pipeline_reuses_saved_answer(tmp_path: Path) -> None:
    client = CountingBriefClient()
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")
    pipeline = MedGemmaPipeline(
        client=client, usage_recorder=recorder, answer_cache=AnswerCache(FakeRedis())
    )

    first = await pipeline.run(_brief_request())
    second = await pipeline.run(_brief_request())

    assert first.response is not None and second.response is not None
    assert first.response.fallback_used is False
    assert second.response.fallback_used is False
    assert second.response.summary_en == first.response.summary_en
    assert client.calls == 1

    real, reused = _entries(tmp_path / "usage.jsonl")
    assert real["service"] == "medgemma_pipeline"
    assert real["real_model_ran"] is True
    assert reused["cache_hit"] is True
    assert reused["reused_tokens"] > 0
    assert real["prompt_version"].startswith("p4_brief:")


async def test_medgemma_pipeline_template_recorded(tmp_path: Path) -> None:
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")
    pipeline = MedGemmaPipeline(client=None, usage_recorder=recorder)

    result = await pipeline.run(_brief_request())

    assert result.response is not None and result.response.fallback_used is True
    (entry,) = _entries(tmp_path / "usage.jsonl")
    assert entry["template_used"] is True
    assert entry["real_model_ran"] is False
    assert entry["error"] == "client_unconfigured"


async def test_app_wellness_summary_reuses_saved_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import llm
    from app.models import Severity
    from tests.conftest import make_event

    transport = CountingTransport()
    _patch_client(monkeypatch, llm, transport)
    recorder = TokenUsageRecorder(tmp_path / "usage.jsonl")
    cache = AnswerCache(FakeRedis())

    first = await llm.summarize_wellness(
        make_event(severity=Severity.P4, event_id="evt-1"),
        vllm_base_url="http://vllm.local",
        usage=recorder,
        cache=cache,
    )
    second = await llm.summarize_wellness(
        make_event(severity=Severity.P4, event_id="evt-2"),
        vllm_base_url="http://vllm.local",
        usage=recorder,
        cache=cache,
    )

    assert first == second
    assert transport.calls == 1
    real, reused = _entries(tmp_path / "usage.jsonl")
    assert real["service"] == "app_wellness"
    assert real["real_model_ran"] is True
    assert reused["cache_hit"] is True
    assert reused["reused_tokens"] == 160


def test_report_script_marks_real_model_ran(tmp_path: Path) -> None:
    log_path = tmp_path / "usage.jsonl"
    recorder = TokenUsageRecorder(log_path)
    common = {
        "service": "event_explanation",
        "model": "google/medgemma-4b-it",
        "prompt_version": "explanation-narrative-v1",
        "evidence": LINES,
        "input_text": "prompt",
        "output_text": "answer",
    }
    recorder.record(**common, latency_ms=12.5, template_used=False, real_model_ran=True)
    recorder.record(
        **common, latency_ms=1.0, template_used=False, cache_hit=True, reused_tokens=160
    )
    recorder.record(**common, latency_ms=0.5, template_used=True)
    out_path = tmp_path / "reports" / "token_usage.json"

    completed = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(ROOT / "scripts" / "token_usage_report.py"),
            "--log",
            str(log_path),
            "--out",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "real_model_ran=True" in completed.stdout

    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["real_model_ran"] is True
    totals = report["totals"]
    assert totals["calls"] == 3
    assert totals["real_model_calls"] == 1
    assert totals["cache_hits"] == 1
    assert totals["template_calls"] == 1
    assert totals["reused_tokens"] == 160
    assert totals["latency_ms"] == 14.0
    assert report["by_service"]["event_explanation"]["calls"] == 3
    assert len(report["calls"]) == 3


def test_report_script_empty_log_marks_no_real_model(tmp_path: Path) -> None:
    out_path = tmp_path / "reports" / "token_usage.json"
    subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(ROOT / "scripts" / "token_usage_report.py"),
            "--log",
            str(tmp_path / "missing.jsonl"),
            "--out",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["real_model_ran"] is False
    assert report["totals"]["calls"] == 0
