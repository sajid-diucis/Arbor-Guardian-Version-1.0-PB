from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

from medgemma_pipeline.boundary_guard import BoundaryGuard, GuardResult
from medgemma_pipeline.fallback_templates import PROVENANCE_TAG_FALLBACK, render_brief
from medgemma_pipeline.phi_scrubber import BanglaEnglishPhiScrubber
from medgemma_pipeline.schemas import (
    ART50_DISCLOSURE,
    OVERRELIANCE_REMINDER,
    MedGemmaBriefRequest,
    MedGemmaBriefResponse,
)

PIPELINE_SUPPRESSED_STATUS = "SUPPRESSED_PROFILING_OPT_OUT"
PROVENANCE_MEDGEMMA = "MEDGEMMA_LOCAL_VLLM"
DEFAULT_MODEL_ID = "google/medgemma-4b-it"
DEFAULT_ADAPTER = "medgemma-qlora-v1"

BRIEF_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary_en": {"type": "string"},
        "summary_bn": {"type": "string"},
    },
    "required": ["summary_en", "summary_bn"],
    "additionalProperties": False,
}


class BriefClient(Protocol):
    async def generate(self, prompt: str, json_schema: dict[str, Any]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class PipelineResult:
    response: MedGemmaBriefResponse | None
    suppressed: bool
    reason: str


class MedGemmaPipeline:
    def __init__(
        self,
        *,
        model_id: str = DEFAULT_MODEL_ID,
        adapter_version: str = DEFAULT_ADAPTER,
        client: BriefClient | None = None,
        boundary_guard: BoundaryGuard | None = None,
        phi_scrubber: BanglaEnglishPhiScrubber | None = None,
    ) -> None:
        self.model_id = model_id
        self.adapter_version = adapter_version
        self.client: BriefClient | None = client
        self.boundary_guard = boundary_guard or BoundaryGuard()
        self.phi_scrubber = phi_scrubber or BanglaEnglishPhiScrubber()

    def _build_prompt(self, request: MedGemmaBriefRequest) -> str:
        locale = request.locale
        return (
            "Produce a short bilingual non-diagnostic wellness brief for a caregiver "
            f"(primary locale={locale}). Stage 1 statistics: z_score={request.z_score:.3f}, "
            f"cusum={request.cusum_value:.3f}, t_i95_minutes={request.t_i95_minutes:.1f}, "
            f"heat_tier={request.heat_tier}. Rules: never diagnose, never prescribe, never "
            "change medication, never set alert thresholds."
        )

    def _input_guard(self, prompt: str) -> GuardResult:
        scrubbed = self.phi_scrubber.scrub(prompt)
        return self.boundary_guard.check_input(scrubbed.text)

    def _fallback(
        self,
        request: MedGemmaBriefRequest,
        reason: str,
        latency_ms: float,
        guardrail_passed: bool,
    ) -> MedGemmaBriefResponse:
        text = render_brief(request, reason)
        return MedGemmaBriefResponse(
            summary_en=text["summary_en"],
            summary_bn=text["summary_bn"],
            provenance_tag=PROVENANCE_TAG_FALLBACK,
            fallback_used=True,
            guardrail_passed=guardrail_passed,
            model_id=self.model_id,
            adapter_version=self.adapter_version,
            latency_ms=latency_ms,
        )

    async def run(self, request: MedGemmaBriefRequest) -> PipelineResult:
        started = time.monotonic()
        if request.consent_status != "ACTIVE":
            return PipelineResult(
                response=None,
                suppressed=True,
                reason=PIPELINE_SUPPRESSED_STATUS,
            )

        prompt = self._build_prompt(request)
        input_result = self._input_guard(prompt)
        if not input_result.allowed:
            latency_ms = (time.monotonic() - started) * 1000.0
            return PipelineResult(
                response=self._fallback(request, input_result.reason, latency_ms, False),
                suppressed=False,
                reason=input_result.reason,
            )

        if self.client is None:
            latency_ms = (time.monotonic() - started) * 1000.0
            return PipelineResult(
                response=self._fallback(request, "client_unconfigured", latency_ms, True),
                suppressed=False,
                reason="client_unconfigured",
            )

        try:
            generated = await self.client.generate(prompt, BRIEF_JSON_SCHEMA)
        except Exception as exc:  # noqa: BLE001 - fallback must swallow transport/parsing errors
            latency_ms = (time.monotonic() - started) * 1000.0
            return PipelineResult(
                response=self._fallback(request, type(exc).__name__, latency_ms, True),
                suppressed=False,
                reason=type(exc).__name__,
            )

        summary_en = str(generated.get("summary_en", "")).strip()
        summary_bn = str(generated.get("summary_bn", "")).strip()
        if not summary_en or not summary_bn:
            latency_ms = (time.monotonic() - started) * 1000.0
            return PipelineResult(
                response=self._fallback(request, "empty_generation", latency_ms, True),
                suppressed=False,
                reason="empty_generation",
            )

        combined = f"{summary_en}\n{summary_bn}"
        output_result = self.boundary_guard.check_output(combined)
        latency_ms = (time.monotonic() - started) * 1000.0
        if not output_result.allowed:
            return PipelineResult(
                response=self._fallback(request, output_result.reason, latency_ms, False),
                suppressed=False,
                reason=output_result.reason,
            )

        response = MedGemmaBriefResponse(
            summary_en=summary_en,
            summary_bn=summary_bn,
            provenance_tag=PROVENANCE_MEDGEMMA,
            art50_disclosure=ART50_DISCLOSURE,
            overreliance_reminder=OVERRELIANCE_REMINDER,
            fallback_used=False,
            guardrail_passed=True,
            model_id=self.model_id,
            adapter_version=self.adapter_version,
            latency_ms=latency_ms,
        )
        return PipelineResult(response=response, suppressed=False, reason="success")
