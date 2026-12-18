from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "firmware" / "esp32_s3" / "audio_adaptation" / "python_reference"))

from prototype_matcher_ref import (  # noqa: E402
    MAX_NVS_PROTOTYPE_BLOB_BYTES,
    PrototypeMatcherRef,
)
from voice_asr_pipeline.router import VoiceASRPipeline  # noqa: E402
from voice_asr_pipeline.schemas import (  # noqa: E402
    ART50_DISCLOSURE,
    VoiceASRRequest,
)
from voice_asr_pipeline.whisper_client import (  # noqa: E402
    WhisperClientProtocol,
    WhisperTimeout,
    WhisperTranscript,
    zeroize_audio,
)


def make_request(**overrides: object) -> VoiceASRRequest:
    defaults: dict[str, object] = {
        "consent_status": "ACTIVE",
        "privacy_paused": False,
        "locale_hint": "bn",
        "dialect_hint": "standard_dhaka",
        "correlation_id": "asr-correlation-1",
        "patient_id": "patient-1",
        "audio_token": "audio-token-1",
        "audio_ttl_seconds": 30,
    }
    defaults.update(overrides)
    return VoiceASRRequest.model_validate(defaults)


class FakeWhisperClient(WhisperClientProtocol):
    def __init__(
        self,
        transcript: WhisperTranscript | None = None,
        error: Exception | None = None,
    ) -> None:
        self.transcript = transcript
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    async def transcribe(
        self, audio: bytearray, locale_hint: str, dialect_hint: str
    ) -> WhisperTranscript:
        self.calls.append((locale_hint, dialect_hint, str(len(audio))))
        if self.error is not None:
            raise self.error
        assert self.transcript is not None
        return self.transcript


def test_zero_llm_isolation_from_voice_asr() -> None:
    critical_files = (
        ROOT / "services" / "ingestion_adapter.py",
        ROOT / "services" / "gateway_safety_gate" / "local_safety_gate.py",
        ROOT / "services" / "cloud_fast_track" / "actuation_worker.py",
    )
    for path in critical_files:
        text = path.read_text(encoding="utf-8").lower()
        assert "voice_asr" not in text, f"voice ASR import leakage in {path}"
        assert "whisper" not in text, f"whisper import leakage in {path}"


def test_audio_purge_and_deletion_flag() -> None:
    audio = bytearray(b"raw-pcm-bytes-for-this-utterance-x")
    client = FakeWhisperClient(WhisperTranscript("পানি খাব", 0.97))
    pipeline = VoiceASRPipeline(client=client)

    async def run() -> tuple[object, bytearray]:
        decision = await pipeline.run(make_request(), audio)
        return decision, audio

    decision, audio = asyncio.run(run())
    assert decision.response is not None
    assert decision.response.raw_audio_deleted is True
    assert decision.raw_audio_deleted is True
    assert audio == bytearray(len(audio))
    assert zeroize_audio(bytearray(4)) is None


def test_consent_and_privacy_pause_enforcement() -> None:
    client = FakeWhisperClient(WhisperTranscript("ঠিক আছি", 0.9))
    pipeline = VoiceASRPipeline(client=client)

    async def run(status: str, paused: bool) -> object:
        return await pipeline.run(
            make_request(consent_status=status, privacy_paused=paused), bytearray(4)
        )

    revoked = asyncio.run(run("REVOKED", False))
    assert revoked.status == "SUPPRESSED_CONSENT_REVOKED"
    assert revoked.response is None and revoked.action is None

    paused = asyncio.run(run("ACTIVE", True))
    assert paused.status == "SUPPRESSED_PRIVACY_PAUSED"

    opted_out = asyncio.run(run("PROFILING_OPT_OUT", False))
    assert opted_out.status == "SUPPRESSED_PROFILING_OPT_OUT"
    assert opted_out.track_b_draft is None
    assert client.calls == []


def test_false_alarm_noise_never_suppresses_emergency_keyword() -> None:
    matcher = PrototypeMatcherRef()
    help_embedding = [1.0 if index % 7 == 0 else 0.0 for index in range(64)]
    matcher.enroll("bangla_help_kws", help_embedding)
    # Poison the noise profile with an embedding identical to the emergency word.
    matcher.add_noise_embedding(help_embedding)

    result = matcher.classify(help_embedding, now_ms=1_000)
    assert result["intent"] == "bangla_help_kws"
    assert result["matched"] is True
    assert result["noise_suppressed"] is False
    assert result["triggered"] is True


def test_whisper_failure_falls_back_cleanly() -> None:
    client = FakeWhisperClient(error=WhisperTimeout("asr timed out"))
    pipeline = VoiceASRPipeline(client=client)
    audio = bytearray(b"audio-that-must-be-purged")

    async def run() -> tuple[object, bytearray]:
        decision = await pipeline.run(make_request(), audio)
        return decision, audio

    decision, audio = asyncio.run(run())
    assert decision.status == "CLOUD_UNAVAILABLE"
    assert decision.response is None
    assert decision.action is None
    assert audio == bytearray(len(audio))


def _center(marks: set[int]) -> list[float]:
    return [1.0 if index in marks else 0.0 for index in range(64)]


def _variant(center: list[float], seed: int) -> list[float]:
    return [value + (0.03 if index == seed else 0.0) for index, value in enumerate(center)]


def test_prototype_matcher_onboarding_and_nvs_size() -> None:
    matcher = PrototypeMatcherRef()
    enrollments = {
        "bangla_help_kws": _center({0, 1, 2}),
        "water_please": _center({3, 4, 5}),
        "i_am_fine": _center({6, 7, 8, 9}),
    }
    for intent, center in enrollments.items():
        for seed in range(3):
            assert matcher.enroll(intent, _variant(center, seed))

    for intent, center in enrollments.items():
        result = matcher.classify(center, now_ms=1_000)
        assert result["intent"] == intent
        assert result["matched"] is True
        assert result["triggered"] is True

    blob = matcher.encode_prototypes()
    assert matcher.serialized_prototype_size() <= MAX_NVS_PROTOTYPE_BLOB_BYTES
    restored = PrototypeMatcherRef.decode_prototypes(blob)
    assert set(restored.prototypes) == set(enrollments)
    restored_result = restored.classify(enrollments["water_please"], now_ms=2_000)
    assert restored_result["intent"] == "water_please"


def test_response_carries_art50_disclosure() -> None:
    client = FakeWhisperClient(WhisperTranscript("পানি খাব", 0.95))
    pipeline = VoiceASRPipeline(client=client)

    async def run() -> object:
        return await pipeline.run(make_request(), bytearray(b"audio"))

    decision = asyncio.run(run())
    assert decision.status == "COMPLETED"
    assert decision.response is not None
    assert decision.response.art50_disclosure == ART50_DISCLOSURE
    assert decision.action is not None
    assert decision.action.ai_generated is True
    if decision.track_b_draft is not None:
        assert decision.track_b_draft.status == "DRAFT_PENDING_HUMAN_CONFIRM"
        assert decision.track_b_draft.confirmed_by_human is False
