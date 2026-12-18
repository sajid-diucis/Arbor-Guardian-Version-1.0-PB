from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from medgemma_pipeline.prompts.registry import (  # noqa: E402
    TASK_P4_BRIEF,
    TASK_TRACK_B_DRAFT,
    PromptRegistry,
    PromptRegistryError,
    verify_evidence_references,
)
from medgemma_pipeline.schemas import MedGemmaBriefRequest  # noqa: E402
from medgemma_pipeline.service import MedGemmaPipeline  # noqa: E402


def make_request() -> MedGemmaBriefRequest:
    return MedGemmaBriefRequest.model_validate(
        {
            "z_score": 1.1,
            "cusum_value": 2.0,
            "t_i95_minutes": 15.0,
            "heat_tier": "P4_HEAT_DIGEST",
            "locale": "en",
            "consent_status": "ACTIVE",
            "correlation_id": "pr-1",
        }
    )


class CaptureClient:
    def __init__(self, result: dict[str, str] | None = None) -> None:
        self.result = result or {"summary_en": "stable and non-urgent", "summary_bn": "স্থিতিশীল"}
        self.prompt = ""
        self.schema: dict[str, object] = {}

    async def generate(self, prompt: str, json_schema: dict[str, object]) -> dict[str, object]:
        self.prompt = prompt
        self.schema = json_schema
        return dict(self.result)


def test_registry_hashes_verify_clean() -> None:
    PromptRegistry().verify_or_raise()


def test_registry_detects_tampered_prompt(tmp_path: Path) -> None:
    source = ROOT / "services" / "medgemma_pipeline" / "prompts"
    copied = tmp_path / "prompts"
    shutil.copytree(source, copied)
    (copied / "system_p4_brief.v1.md").write_text("tampered\n", encoding="utf-8")

    registry = PromptRegistry(prompts_dir=copied)
    mismatches = registry.verify()
    assert any(item.relative_path == "system_p4_brief.v1.md" for item in mismatches)
    with pytest.raises(PromptRegistryError):
        registry.verify_or_raise()


def test_registry_missing_file_fails_closed(tmp_path: Path) -> None:
    source = ROOT / "services" / "medgemma_pipeline" / "prompts"
    copied = tmp_path / "prompts"
    shutil.copytree(source, copied)
    (copied / "few_shot_examples.v1.jsonl").unlink()

    registry = PromptRegistry(prompts_dir=copied)
    with pytest.raises(PromptRegistryError):
        registry.load_few_shots(TASK_P4_BRIEF, "en")


def test_p4_schema_is_strict_and_evidence_free_extras() -> None:
    registry = PromptRegistry()
    schema = registry.load_json_schema(TASK_P4_BRIEF)
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"summary_en", "summary_bn"}


def test_track_b_schema_locks_draft_pending() -> None:
    registry = PromptRegistry()
    schema = registry.load_json_schema(TASK_TRACK_B_DRAFT)
    properties = schema["properties"]
    assert properties["status"]["const"] == "DRAFT_PENDING_HUMAN_CONFIRM"
    assert properties["confirmed_by_human"]["const"] is False
    assert "evidence_ref" in properties["properties"]["required"]


def test_few_shot_examples_are_valid_jsonl() -> None:
    registry = PromptRegistry()
    rows = registry.load_few_shots(TASK_P4_BRIEF, "en")
    assert rows
    assert all(row["role"] in {"user", "assistant"} for row in rows)
    assistant = next(row for row in rows if row["role"] == "assistant")
    payload = json.loads(assistant["content"])
    assert set(payload) == {"summary_en", "summary_bn"}


def test_render_prompt_is_deterministic_and_locale_aware() -> None:
    registry = PromptRegistry()
    context = {
        "z_score": 1.1,
        "cusum_value": 2.0,
        "t_i95_minutes": 15.0,
        "heat_tier": "P4_HEAT_DIGEST",
    }
    first = registry.render_prompt(TASK_P4_BRIEF, "bn", context)
    second = registry.render_prompt(TASK_P4_BRIEF, "bn", context)
    english = registry.render_prompt(TASK_P4_BRIEF, "en", context)
    assert first == second
    assert first != english
    assert "[SYSTEM]" in first
    assert "z_score" in first


def test_evidence_reference_verification() -> None:
    valid = {
        "patient_id": "p1",
        "properties": {"evidence_ref": "heat_tier"},
        "status": "DRAFT_PENDING_HUMAN_CONFIRM",
        "confirmed_by_human": False,
    }
    assert verify_evidence_references(valid) == ()

    invalid = {
        "patient_id": "p1",
        "properties": {"evidence_ref": "made_up_field"},
        "status": "DRAFT_PENDING_HUMAN_CONFIRM",
        "confirmed_by_human": False,
    }
    assert verify_evidence_references(invalid)

    unconfirmed = dict(valid, confirmed_by_human=True)
    assert verify_evidence_references(unconfirmed)


def test_unknown_task_fails_closed() -> None:
    registry = PromptRegistry()
    with pytest.raises(PromptRegistryError):
        registry.load_prompt("p2_emergency")


def test_service_uses_pinned_prompt_and_schema() -> None:
    client = CaptureClient()
    pipeline = MedGemmaPipeline(client=client)

    async def run() -> object:
        return await pipeline.run(make_request())

    result = asyncio.run(run())
    assert result.response is not None
    assert result.response.fallback_used is False
    assert "[SYSTEM]" in client.prompt
    assert "z_score" in client.prompt
    assert client.schema["additionalProperties"] is False
    assert set(client.schema["required"]) == {"summary_en", "summary_bn"}
