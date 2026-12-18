from __future__ import annotations

import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ART50_DISCLOSURE = "AI-generated wellness summary — not a medical diagnosis"

ConsentStatus = Literal["ACTIVE", "REVOKED", "PROFILING_OPT_OUT"]
LocaleHint = Literal["bn", "en"]
DialectHint = Literal["standard_dhaka", "sylheti", "chittagonian", "unknown"]
IntentCategory = Literal["NON_URGENT_REQUEST", "WELLNESS_CHECK", "UNKNOWN"]
DecisionStatus = Literal[
    "COMPLETED",
    "SUPPRESSED_CONSENT_REVOKED",
    "SUPPRESSED_PRIVACY_PAUSED",
    "SUPPRESSED_PROFILING_OPT_OUT",
    "CLOUD_UNAVAILABLE",
    "GUARD_BLOCKED",
]


class VoiceASRRequest(BaseModel):
    """Scrubbed metadata only; the transient audio reference has a strict TTL."""

    consent_status: ConsentStatus
    privacy_paused: bool = False
    locale_hint: LocaleHint = "bn"
    dialect_hint: DialectHint = "unknown"
    correlation_id: str = Field(min_length=1, max_length=128)
    patient_id: str = Field(default="", max_length=128)
    audio_token: str = Field(min_length=1, max_length=256)
    audio_ttl_seconds: int = Field(default=30, ge=1, le=300)


class VoiceASRResponse(BaseModel):
    """Normalized NFC Bangla transcript; raw audio is always reported deleted."""

    transcript_bn: str
    confidence: float = Field(ge=0.0, le=1.0)
    intent_category: IntentCategory
    art50_disclosure: str = ART50_DISCLOSURE
    raw_audio_deleted: Literal[True] = True
    correlation_id: str = Field(min_length=1)

    @field_validator("transcript_bn")
    @classmethod
    def _normalize_bangla(cls, value: str) -> str:
        return unicodedata.normalize("NFC", value.strip())

    @field_validator("art50_disclosure")
    @classmethod
    def _disclosure_must_be_exact(cls, value: str) -> str:
        if value != ART50_DISCLOSURE:
            raise ValueError("Art. 50 disclosure must match the canonical string")
        return value


class ActionPlan(BaseModel):
    """Deterministic non-urgent caregiver notification produced from a transcript."""

    notification_type: Literal["HYDRATION_REMINDER", "WELLNESS_CHECKIN_SUMMARY"]
    text_bn: str
    text_en: str
    art50_disclosure: str = ART50_DISCLOSURE
    ai_generated: bool = True
    non_diagnostic_disclaimer: bool = True


class ASRTrackBDraft(BaseModel):
    """Candidate Neo4j edge; can never commit without human confirmation."""

    patient_id: str = Field(min_length=1)
    correlation_id: str = Field(min_length=1)
    source_node: str
    target_node: str
    edge_type: str = "MENTIONED_REQUEST"
    properties: dict[str, Any] = Field(default_factory=dict)
    status: Literal["DRAFT_PENDING_HUMAN_CONFIRM"] = "DRAFT_PENDING_HUMAN_CONFIRM"
    confirmed_by_human: bool = False

    @model_validator(mode="after")
    def _draft_must_stay_pending(self) -> ASRTrackBDraft:
        if self.status != "DRAFT_PENDING_HUMAN_CONFIRM":
            raise ValueError("ASR Track-B drafts must remain DRAFT_PENDING_HUMAN_CONFIRM")
        if self.confirmed_by_human:
            raise ValueError("ASR Track-B drafts cannot self-confirm")
        return self


class VoiceASRDecision(BaseModel):
    correlation_id: str
    status: DecisionStatus
    response: VoiceASRResponse | None = None
    action: ActionPlan | None = None
    track_b_draft: ASRTrackBDraft | None = None
    guard_passed: bool = True
    reason: str = ""
    raw_audio_deleted: Literal[True] = True
