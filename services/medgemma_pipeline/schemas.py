from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ART50_DISCLOSURE = "AI-generated wellness summary — not a medical diagnosis"

OVERRELIANCE_REMINDER = (
    "This automated brief supports, and does not replace, conversation with a qualified "
    "caregiver. If symptoms feel urgent, contact local emergency services."
)

Locale = Literal["bn", "en"]
ConsentStatus = Literal["ACTIVE", "REVOKED", "PROFILING_OPT_OUT"]
HeatTier = Literal["NO_ADVISORY", "P3_MILD", "P4_HEAT_DIGEST", "ENV_HEAT_ADVISORY_HIGH"]
DraftStatus = Literal["DRAFT_PENDING_HUMAN_CONFIRM"]


class MedGemmaBriefRequest(BaseModel):
    """Strictly scrubbed Stage 1 statistics; no raw text or biometrics enter here."""

    z_score: float = Field(description="Standardized residual from the Student-t v=5 model")
    cusum_value: float = Field(ge=0.0, description="Nightly upper CUSUM statistic")
    t_i95_minutes: float = Field(ge=0.0, description="Patient 95th percentile bathroom duration")
    heat_tier: HeatTier = Field(description="Dhaka heat policy tier")
    locale: Locale
    consent_status: ConsentStatus = Field(
        description="PDPA 2026 consent state; PROFILING_OPT_OUT bypasses the LLM"
    )
    correlation_id: str = Field(min_length=1, description="Idempotency/correlation key")


class MedGemmaBriefResponse(BaseModel):
    summary_en: str
    summary_bn: str
    provenance_tag: str
    art50_disclosure: str = ART50_DISCLOSURE
    overreliance_reminder: str = OVERRELIANCE_REMINDER
    fallback_used: bool
    guardrail_passed: bool
    model_id: str
    adapter_version: str
    latency_ms: float = Field(ge=0.0)

    @field_validator("art50_disclosure")
    @classmethod
    def _disclosure_must_be_exact(cls, value: str) -> str:
        if value != ART50_DISCLOSURE:
            raise ValueError("Art. 50 disclosure must match the canonical string")
        return value


class TrackBDraftPayload(BaseModel):
    """Candidate Neo4j edge; never committed as ground truth without human sign-off."""

    patient_id: str
    correlation_id: str
    source_node: str
    target_node: str
    edge_type: str
    properties: dict[str, Any] = Field(default_factory=dict)
    status: DraftStatus = Field(default="DRAFT_PENDING_HUMAN_CONFIRM", frozen=True)
    confirmed_by_human: bool = Field(default=False)

    @model_validator(mode="after")
    def _draft_must_stay_unconfirmed(self) -> TrackBDraftPayload:
        if self.status != "DRAFT_PENDING_HUMAN_CONFIRM":
            raise ValueError("Track-B payloads must remain DRAFT_PENDING_HUMAN_CONFIRM")
        if self.confirmed_by_human:
            raise ValueError("Track-B drafts cannot be self-confirmed by the model")
        return self
