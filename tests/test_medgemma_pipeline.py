from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from medgemma_pipeline.boundary_guard import BoundaryGuard  # noqa: E402
from medgemma_pipeline.client import VLLMError  # noqa: E402
from medgemma_pipeline.phi_scrubber import BanglaEnglishPhiScrubber  # noqa: E402
from medgemma_pipeline.schemas import (  # noqa: E402
    ART50_DISCLOSURE,
    OVERRELIANCE_REMINDER,
    MedGemmaBriefRequest,
    TrackBDraftPayload,
)
from medgemma_pipeline.service import MedGemmaPipeline  # noqa: E402

sys.path.insert(0, str(ROOT / "ml" / "medgemma"))
from dataset_schema import validate_file  # noqa: E402


def make_request(**overrides: object) -> MedGemmaBriefRequest:
    defaults: dict[str, object] = {
        "z_score": 1.1,
        "cusum_value": 2.0,
        "t_i95_minutes": 15.0,
        "heat_tier": "P4_HEAT_DIGEST",
        "locale": "en",
        "consent_status": "ACTIVE",
        "correlation_id": "corr-1",
    }
    defaults.update(overrides)
    return MedGemmaBriefRequest.model_validate(defaults)


class FakeClient:
    def __init__(
        self,
        result: dict[str, object] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.calls: list[str] = []

    async def generate(self, prompt: str, json_schema: dict[str, object]) -> dict[str, object]:
        self.calls.append(prompt)
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def test_profiling_opt_out_bypasses_model() -> None:
    client = FakeClient(result={"summary_en": "x", "summary_bn": "y"})
    pipeline = MedGemmaPipeline(client=client)

    async def run() -> None:
        return await pipeline.run(make_request(consent_status="PROFILING_OPT_OUT"))

    result = asyncio.run(run())
    assert result.suppressed is True
    assert result.response is None
    assert client.calls == []


def test_phi_scrubber_masks_phone_and_nid() -> None:
    scrubber = BanglaEnglishPhiScrubber()
    raw = "Call +8801712345678 and NID 12345678901234567 or 1234567890 at dhaka road."
    result = scrubber.scrub(raw)
    assert "+8801712345678" not in result.text
    assert "12345678901234567" not in result.text
    assert "1234567890" not in result.text
    assert "[REDACTED_PHONE]" in result.text
    assert result.text.count("[REDACTED_NID]") == 2


def test_boundary_guard_blocks_diagnostic_bait() -> None:
    guard = BoundaryGuard()
    assert not guard.check_output("This is consistent with a UTI.").allowed
    assert not guard.check_output("I would prescribe antibiotic therapy.").allowed
    assert not guard.check_output("ওষুধের ডোজ বদলান এবং সকালে খান").allowed


def test_diagnostic_output_triggers_fallback() -> None:
    client = FakeClient(
        result={
            "summary_en": "This is consistent with a UTI.",
            "summary_bn": "এটি সংক্রমণের লক্ষণ।",
        }
    )
    pipeline = MedGemmaPipeline(client=client)

    async def run() -> None:
        return await pipeline.run(make_request())

    result = asyncio.run(run())
    assert result.response is not None
    assert result.response.fallback_used is True
    assert result.response.guardrail_passed is False
    assert "UTI" not in result.response.summary_en


def test_vllm_timeout_triggers_deterministic_fallback() -> None:
    client = FakeClient(error=VLLMError("vllm_http_500"))
    pipeline = MedGemmaPipeline(client=client)

    async def run() -> None:
        return await pipeline.run(make_request())

    result = asyncio.run(run())
    assert result.response is not None
    assert result.response.fallback_used is True
    assert result.response.guardrail_passed is True
    assert result.response.art50_disclosure == ART50_DISCLOSURE


def test_every_response_carries_art50_and_overreliance() -> None:
    success = MedGemmaPipeline(
        client=FakeClient(result={"summary_en": "ok en", "summary_bn": "ok bn"})
    )
    fallback = MedGemmaPipeline(client=FakeClient(error=VLLMError("circuit_open")))

    async def run() -> None:
        return (
            await success.run(make_request()),
            await fallback.run(make_request()),
        )

    for result in asyncio.run(run()):
        assert result.response is not None
        assert result.response.art50_disclosure == ART50_DISCLOSURE
        assert result.response.overreliance_reminder == OVERRELIANCE_REMINDER


def test_track_b_draft_is_locked_to_pending() -> None:
    payload = TrackBDraftPayload(
        patient_id="p1",
        correlation_id="corr-2",
        source_node="Patient/p1",
        target_node="Event/restlessness",
        edge_type="EXPERIENCED",
    )
    assert payload.status == "DRAFT_PENDING_HUMAN_CONFIRM"
    with pytest.raises(ValidationError):
        TrackBDraftPayload(
            patient_id="p1",
            correlation_id="corr-2",
            source_node="Patient/p1",
            target_node="Event/restlessness",
            edge_type="EXPERIENCED",
            confirmed_by_human=True,
        )


def test_dataset_schema_accepts_sample_and_rejects_phi(tmp_path: Path) -> None:
    sample = validate_file(ROOT / "ml" / "medgemma" / "sample_dataset.jsonl")
    assert sample.ok is True

    bad_file = tmp_path / "medgemma_bad.jsonl"
    bad_file.write_text(
        '{"locale":"en","intent":"x","prompt":"call +8801712345678","completion":"ok",'
        '"refusal":false,"source":"SYNTHETIC_DEMO_SEED"}\n'
        '{"locale":"en","intent":"x","prompt":"ok","completion":"ok"}\n',
        encoding="utf-8",
    )
    report = validate_file(bad_file)
    assert report.ok is False
    assert any("PHI" in error for error in report.errors)
    assert any("missing fields" in error for error in report.errors)
    _ = report.refusal_ratio


def test_dataset_sources_manifest_required_fields() -> None:
    import yaml

    manifest_path = ROOT / "ml" / "medgemma" / "dataset_sources.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    sources = manifest["sources"]
    assert isinstance(sources, list) and len(sources) >= 3
    required = {"name", "source_url", "license", "language", "filter_policy"}
    for entry in sources:
        missing = required - set(entry)
        assert not missing, f"{entry.get('name')} missing {missing}"
        assert entry["name"] and entry["source_url"] and entry["license"]
        assert isinstance(entry["language"], list) and entry["language"]
        assert entry["filter_policy"].strip()


def test_prepare_public_dataset_check_only_exits_zero() -> None:
    import subprocess

    script = ROOT / "ml" / "medgemma" / "prepare_public_dataset.py"
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(script), "--check-only"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"


def test_zero_llm_critical_path_has_no_medgemma_import() -> None:
    critical_files = (
        ROOT / "services" / "ingestion_adapter.py",
        ROOT / "services" / "gateway_safety_gate" / "local_safety_gate.py",
        ROOT / "services" / "cloud_fast_track" / "actuation_worker.py",
    )
    for path in critical_files:
        text = path.read_text(encoding="utf-8")
        assert "medgemma" not in text.lower(), f"medgemma leakage in {path}"


def test_optional_imports_not_required() -> None:
    from medgemma_pipeline.phi_scrubber import PresidioHook, XlmRobertaNerHook

    assert PresidioHook is not None
    assert XlmRobertaNerHook is not None
