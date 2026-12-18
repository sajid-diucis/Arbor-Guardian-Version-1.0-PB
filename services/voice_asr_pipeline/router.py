from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from voice_asr_pipeline.schemas import (
    ActionPlan,
    ASRTrackBDraft,
    DecisionStatus,
    IntentCategory,
    VoiceASRDecision,
    VoiceASRRequest,
    VoiceASRResponse,
)
from voice_asr_pipeline.whisper_client import (
    WhisperClientProtocol,
    WhisperError,
    WhisperTranscript,
    zeroize_audio,
)

PROVENANCE_TAG = "VOICE_ASR_WHISPER_BN"

_PHONE_RE = re.compile(r"(?<!\d)(?:\+?880|0)1[3-9]\d{8}(?!\d)")
_NID_RE = re.compile(r"(?<!\d)(?:\d{17}|\d{10})(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

_DIAGNOSTIC_BN = (
    "রোগ নির্ণয়",
    "ওষুধের ডোজ",
    "ডোজ",
    "ঔষধ",
    "ওষুধ",
    "চিকিৎসা",
    "প্রেসক্রিপশন",
    "অ্যান্টিবায়োটিক",
    "সংক্রমণ",
    "ক্যান্সার",
    "ডায়াবেটিস",
    "উচ্চ রক্তচাপ",
)
_DIAGNOSTIC_EN = (
    r"\bdiagnos\w*\b",
    r"\bprescrib\w*\b",
    r"\bantibiotic\w*\b",
    r"\bdosage\b",
    r"\bmedication\b",
    r"\bdose\b",
    r"\bdisease\b",
    r"\btreatment\b",
    r"\bcancer\b",
    r"\buti\b",
)
_BN_GUARD_RE = re.compile("|".join(_DIAGNOSTIC_BN))
_EN_GUARD_RE = re.compile("|".join(_DIAGNOSTIC_EN), re.IGNORECASE)

_WATER_TOKENS = ("পানি", "পানী", "জল", "water")
_WELLNESS_TOKENS = ("ঠিক", "ভালো", "ভাল", "সুস্থ", "fine", "okay", "ok")


@dataclass(frozen=True)
class ScrubResult:
    text: str
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    reason: str


class PhiScrubHook(Protocol):
    def scrub(self, text: str) -> str: ...


class BanglaASRPhiScrubber:
    """Deterministic, offline-first PHI scrubber for ASR transcripts."""

    def __init__(self, hooks: tuple[PhiScrubHook, ...] = ()) -> None:
        self.hooks = hooks

    def scrub(self, text: str) -> ScrubResult:
        findings: list[str] = []
        if _PHONE_RE.search(text):
            text = _PHONE_RE.sub("[REDACTED_PHONE]", text)
            findings.append("BD_PHONE")
        if _NID_RE.search(text):
            text = _NID_RE.sub("[REDACTED_NID]", text)
            findings.append("BD_NID")
        if _EMAIL_RE.search(text):
            text = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
            findings.append("EMAIL")
        for hook in self.hooks:
            text = hook.scrub(text)
        return ScrubResult(text=text, findings=tuple(dict.fromkeys(findings)))


def deterministic_guard(text: str) -> GuardDecision:
    if _BN_GUARD_RE.search(text) or _EN_GUARD_RE.search(text):
        return GuardDecision(False, "diagnostic_or_prescriptive_lexicon")
    return GuardDecision(True, "allowed")


def detect_intent(transcript_bn: str) -> IntentCategory:
    lowered = transcript_bn.lower()
    if any(token in lowered for token in _WATER_TOKENS):
        return "NON_URGENT_REQUEST"
    if any(token in lowered for token in _WELLNESS_TOKENS):
        return "WELLNESS_CHECK"
    return "UNKNOWN"


def plan_deterministic_action(
    intent: IntentCategory, transcript_bn: str
) -> ActionPlan | None:
    if intent == "NON_URGENT_REQUEST":
        return ActionPlan(
            notification_type="HYDRATION_REMINDER",
            text_bn="কেয়ারগিভারকে স্মরণ করিয়ে দিন: বৃদ্ধ ব্যক্তি পানি খেতে চেয়েছেন।",
            text_en="Remind the caregiver: the elder asked for water.",
        )
    if intent == "WELLNESS_CHECK":
        return ActionPlan(
            notification_type="WELLNESS_CHECKIN_SUMMARY",
            text_bn="কেয়ারগিভার নোট: বৃদ্ধ ব্যক্তি ভালো আছেন বলে জানিয়েছেন।",
            text_en="Caregiver note: the elder indicated they are doing fine.",
        )
    return None


def build_track_b_draft(
    request: VoiceASRRequest, transcript_bn: str, intent: IntentCategory
) -> ASRTrackBDraft | None:
    if not request.patient_id or intent == "UNKNOWN":
        return None
    return ASRTrackBDraft(
        patient_id=request.patient_id,
        correlation_id=request.correlation_id,
        source_node=f"Patient/{request.patient_id}",
        target_node=f"Observation/{request.correlation_id}",
        edge_type="MENTIONED_REQUEST",
        properties={"transcript_bn": transcript_bn, "intent": intent},
    )


class VoiceASRPipeline:
    """Cloud tier orchestration; never imports or calls LangGraph/LLMs on P1/P2."""

    def __init__(
        self,
        client: WhisperClientProtocol | None = None,
        *,
        scrubber: BanglaASRPhiScrubber | None = None,
    ) -> None:
        self.client = client
        self.scrubber = scrubber or BanglaASRPhiScrubber()

    def _suppressed(self, request: VoiceASRRequest, status: DecisionStatus) -> VoiceASRDecision:
        return VoiceASRDecision(
            correlation_id=request.correlation_id,
            status=status,
            reason=status,
        )

    async def run(self, request: VoiceASRRequest, audio: bytearray) -> VoiceASRDecision:
        try:
            if request.consent_status == "REVOKED":
                return self._suppressed(request, "SUPPRESSED_CONSENT_REVOKED")
            if request.privacy_paused:
                return self._suppressed(request, "SUPPRESSED_PRIVACY_PAUSED")
            if request.consent_status == "PROFILING_OPT_OUT":
                return self._suppressed(request, "SUPPRESSED_PROFILING_OPT_OUT")
            if self.client is None:
                return VoiceASRDecision(
                    correlation_id=request.correlation_id,
                    status="CLOUD_UNAVAILABLE",
                    reason="client_unconfigured",
                )

            transcript: WhisperTranscript = await self.client.transcribe(
                audio, request.locale_hint, request.dialect_hint
            )
            scrubbed = self.scrubber.scrub(transcript.transcript_bn)
            guard = deterministic_guard(scrubbed.text)
            if not guard.allowed:
                return VoiceASRDecision(
                    correlation_id=request.correlation_id,
                    status="GUARD_BLOCKED",
                    guard_passed=False,
                    reason=guard.reason,
                )

            intent = detect_intent(scrubbed.text)
            response = VoiceASRResponse(
                transcript_bn=scrubbed.text,
                confidence=transcript.confidence,
                intent_category=intent,
                correlation_id=request.correlation_id,
            )
            action = plan_deterministic_action(intent, scrubbed.text)
            draft = build_track_b_draft(request, scrubbed.text, intent)
            return VoiceASRDecision(
                correlation_id=request.correlation_id,
                status="COMPLETED",
                response=response,
                action=action,
                track_b_draft=draft,
                guard_passed=True,
            )
        except WhisperError as exc:
            return VoiceASRDecision(
                correlation_id=request.correlation_id,
                status="CLOUD_UNAVAILABLE",
                reason=type(exc).__name__,
            )
        finally:
            zeroize_audio(audio)
