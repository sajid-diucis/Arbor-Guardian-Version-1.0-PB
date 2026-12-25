"""Daytime voice report: connects the non-urgent ASR pipeline to care pathway.

Flow: consent + pause check -> speech-to-text -> PHI scrub -> safety guard ->
show the scrubbed text. The person must confirm the text before the danger-sign
list uses it; an unclear confirmation is "not sure" (fail safe -> call 999).
Transient audio is zeroised immediately after transcription. This module is
non-urgent only: the P1/P2 SOS path never imports or awaits it.
"""

from __future__ import annotations

import base64
import binascii
import os
import sys
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

_SERVICES_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICES_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICES_ROOT))

from danger import DISCLAIMER  # noqa: E402
from voice_asr_pipeline.router import VoiceASRPipeline  # noqa: E402
from voice_asr_pipeline.schemas import (  # noqa: E402
    ConsentStatus,
    DialectHint,
    LocaleHint,
    VoiceASRRequest,
)
from voice_asr_pipeline.whisper_client import WhisperClient  # noqa: E402

if TYPE_CHECKING:
    from store import CarePathwayStore

CONFIRMATION_STATUS = {"yes": "CONFIRMED", "no": "REJECTED", "not sure": "NOT_SURE"}


def build_pipeline() -> VoiceASRPipeline:
    base_url = os.getenv("WHISPER_BASE_URL", "http://127.0.0.1:8000")
    timeout_s = float(os.getenv("WHISPER_TIMEOUT_S", "4.0"))
    return VoiceASRPipeline(client=WhisperClient(base_url, timeout_seconds=timeout_s))


async def run_voice_report(
    pipeline: VoiceASRPipeline,
    store: CarePathwayStore,
    *,
    patient_id: str,
    audio_base64: str,
    privacy_paused: bool = False,
    locale_hint: str = "bn",
    dialect_hint: str = "unknown",
) -> dict[str, Any]:
    """Consent/pause gate -> ASR -> scrub -> guard -> show text; audio zeroised."""
    try:
        audio = bytearray(base64.b64decode(audio_base64, validate=True))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("audio_base64 is not valid base64") from exc

    consent = await store.consent_status(patient_id)
    # UNKNOWN or any non-granted status fails closed for the non-urgent path.
    consent_status = consent if consent in {"ACTIVE", "PROFILING_OPT_OUT"} else "REVOKED"
    request = VoiceASRRequest(
        consent_status=cast(ConsentStatus, consent_status),
        privacy_paused=privacy_paused,
        locale_hint=cast(LocaleHint, locale_hint),
        dialect_hint=cast(DialectHint, dialect_hint),
        correlation_id=uuid.uuid4().hex,
        patient_id=patient_id,
        audio_token="transient",  # noqa: S106
    )
    decision = await pipeline.run(request, audio)
    if decision.status == "COMPLETED" and decision.response is not None:
        record = await store.create_daytime_report(
            patient_id, decision.response.transcript_bn, decision.response.confidence
        )
        return {
            "report_id": record["report_id"],
            "patient_id": patient_id,
            "status": "PENDING_CONFIRMATION",
            "text_bn": decision.response.transcript_bn,
            "confidence": decision.response.confidence,
            "art50_disclosure": decision.response.art50_disclosure,
            "raw_audio_deleted": True,
            "disclaimer": DISCLAIMER,
        }
    return {
        "status": decision.status,
        "reason": decision.reason,
        "raw_audio_deleted": True,
    }
