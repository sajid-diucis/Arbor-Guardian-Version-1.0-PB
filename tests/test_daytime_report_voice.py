"""Daytime voice report tests with a mock speech server (httpx.MockTransport).

Covers consent/pause gating, speech-to-text, PHI scrub, safety guard, showing
the text, person confirmation before the danger-sign list uses it (unclear ->
"not sure"), immediate audio deletion, and that SOS never waits for ASR.
"""
from __future__ import annotations

import asyncio
import base64
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "care_pathway"))
sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))

import httpx  # noqa: E402
import pytest  # noqa: E402
from stage1_worker import Stage1Worker  # noqa: E402
from voice_asr_pipeline.router import VoiceASRPipeline  # noqa: E402
from voice_asr_pipeline.schemas import VoiceASRRequest  # noqa: E402
from voice_asr_pipeline.whisper_client import WhisperClient  # noqa: E402

import services.care_pathway.main as main  # noqa: E402


class FakeStore:
    def __init__(self) -> None:
        self.consent = "ACTIVE"
        self.daytime_reports: dict[str, dict[str, Any]] = {}
        self.danger_reports: list[dict[str, Any]] = []

    async def consent_status(self, patient_id: str) -> str:
        return self.consent

    async def create_daytime_report(
        self, patient_id: str, transcript_bn: str, confidence: float
    ) -> dict[str, Any]:
        record = {
            "report_id": f"daytime-{len(self.daytime_reports) + 1}",
            "patient_id": patient_id,
            "transcript_bn": transcript_bn,
            "confidence": confidence,
            "status": "PENDING_CONFIRMATION",
        }
        self.daytime_reports[record["report_id"]] = record
        return record

    async def get_daytime_report(self, report_id: str) -> dict[str, Any] | None:
        return self.daytime_reports.get(report_id)

    async def set_daytime_report_status(self, report_id: str, status: str) -> None:
        if report_id in self.daytime_reports:
            self.daytime_reports[report_id]["status"] = status

    async def create_danger_report(
        self,
        patient_id: str,
        answers: dict[str, str],
        result: str,
        daytime_report_id: str | None = None,
        confirmation_status: str | None = None,
    ) -> dict[str, Any]:
        record = {
            "report_id": "report-1",
            "patient_id": patient_id,
            "answers": answers,
            "result": result,
            "daytime_report_id": daytime_report_id,
            "confirmation_status": confirmation_status,
        }
        self.danger_reports.append(record)
        return record


def make_pipeline(handler: Any) -> VoiceASRPipeline:
    client = WhisperClient("http://mock-speech", transport=httpx.MockTransport(handler))
    return VoiceASRPipeline(client=client)


def speech_handler(text: str, confidence: float = 0.9) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        return httpx.Response(200, json={"text": text, "confidence": confidence})

    return handler


def make_request(consent: str = "ACTIVE", paused: bool = False) -> VoiceASRRequest:
    return VoiceASRRequest(
        consent_status=consent,
        privacy_paused=paused,
        correlation_id="corr-1",
        patient_id="p1",
        audio_token="transient",  # noqa: S106
    )


async def test_transcribe_scrub_guard_show_then_delete_audio() -> None:
    pipeline = make_pipeline(
        speech_handler("আমি ভালো আছি। আমার ফোন 01712345678 রাখুন")
    )
    audio = bytearray(b"RIFF-fake-audio-bytes")
    decision = await pipeline.run(make_request(), audio)
    assert decision.status == "COMPLETED"
    assert decision.guard_passed is True
    assert decision.response is not None
    assert "[REDACTED_PHONE]" in decision.response.transcript_bn
    assert "01712345678" not in decision.response.transcript_bn
    assert decision.response.raw_audio_deleted is True
    assert decision.response.art50_disclosure
    assert all(byte == 0 for byte in audio), "audio must be zeroised right after"


async def test_guard_blocks_diagnostic_text() -> None:
    pipeline = make_pipeline(speech_handler("আমার ডায়াবেটিস আছে"))
    audio = bytearray(b"audio")
    decision = await pipeline.run(make_request(), audio)
    assert decision.status == "GUARD_BLOCKED"
    assert decision.response is None
    assert all(byte == 0 for byte in audio)


@pytest.mark.parametrize(
    ("consent", "paused", "expected"),
    [
        ("REVOKED", False, "SUPPRESSED_CONSENT_REVOKED"),
        ("ACTIVE", True, "SUPPRESSED_PRIVACY_PAUSED"),
        ("PROFILING_OPT_OUT", False, "SUPPRESSED_PROFILING_OPT_OUT"),
    ],
)
async def test_suppression_skips_speech_server(
    consent: str, paused: bool, expected: str
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json={"text": "ঠিক", "confidence": 0.9})

    pipeline = make_pipeline(handler)
    audio = bytearray(b"audio")
    decision = await pipeline.run(make_request(consent, paused), audio)
    assert decision.status == expected
    assert calls["count"] == 0, "suppressed requests must not reach the speech server"
    assert all(byte == 0 for byte in audio)


async def test_speech_server_failure_deletes_audio() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("mock speech server down")

    pipeline = make_pipeline(handler)
    audio = bytearray(b"audio")
    decision = await pipeline.run(make_request(), audio)
    assert decision.status == "CLOUD_UNAVAILABLE"
    assert decision.response is None
    assert all(byte == 0 for byte in audio)


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> FakeStore:
    fake = FakeStore()
    monkeypatch.setattr(main, "store", fake)
    monkeypatch.setattr(
        main, "voice_pipeline", make_pipeline(speech_handler("আমি ভালো আছি"))
    )
    return fake


@pytest.fixture
async def client() -> Any:
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


def audio_payload(**extra: Any) -> dict[str, Any]:
    return {
        "patient_id": "p1",
        "audio_base64": base64.b64encode(b"fake-audio").decode("ascii"),
        **extra,
    }


async def test_voice_endpoint_shows_text_pending_confirmation(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    response = await client.post("/api/v1/daytime-report/voice", json=audio_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PENDING_CONFIRMATION"
    assert body["text_bn"] == "আমি ভালো আছি"
    assert body["raw_audio_deleted"] is True
    assert body["disclaimer"]
    assert body["report_id"] in wired.daytime_reports


async def test_voice_endpoint_revoked_consent(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    wired.consent = "REVOKED"
    body = (await client.post("/api/v1/daytime-report/voice", json=audio_payload())).json()
    assert body["status"] == "SUPPRESSED_CONSENT_REVOKED"
    assert wired.daytime_reports == {}


async def test_voice_endpoint_unknown_consent_fails_closed(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    wired.consent = "UNKNOWN"
    body = (await client.post("/api/v1/daytime-report/voice", json=audio_payload())).json()
    assert body["status"] == "SUPPRESSED_CONSENT_REVOKED"
    assert wired.daytime_reports == {}


async def test_voice_endpoint_privacy_paused(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    body = (
        await client.post(
            "/api/v1/daytime-report/voice", json=audio_payload(privacy_paused=True)
        )
    ).json()
    assert body["status"] == "SUPPRESSED_PRIVACY_PAUSED"


async def test_voice_endpoint_bad_base64(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    response = await client.post(
        "/api/v1/daytime-report/voice",
        json={"patient_id": "p1", "audio_base64": "!!!not-base64!!!"},
    )
    assert response.status_code == 422


async def _make_report(client: httpx.AsyncClient) -> str:
    body = (await client.post("/api/v1/daytime-report/voice", json=audio_payload())).json()
    return str(body["report_id"])


async def test_confirm_yes_then_list_uses_answers(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    report_id = await _make_report(client)
    confirm = await client.post(
        f"/api/v1/daytime-report/{report_id}/confirm", json={"confirmation": "yes"}
    )
    assert confirm.json()["status"] == "CONFIRMED"
    answers = {
        "chest_pain": "no",
        "trouble_breathing": "no",
        "sudden_weakness_or_slurred_speech": "no",
        "heavy_bleeding": "no",
        "head_injury_after_fall": "no",
        "cannot_be_woken": "no",
    }
    report = await client.post(
        "/api/v1/danger-signs",
        json={"patient_id": "p1", "answers": answers, "daytime_report_id": report_id},
    )
    assert report.json()["result"] == "Offer a clinic visit"
    assert report.json()["confirmation_status"] == "CONFIRMED"


async def test_unclear_confirmation_means_not_sure(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    report_id = await _make_report(client)
    confirm = await client.post(
        f"/api/v1/daytime-report/{report_id}/confirm", json={"confirmation": "জানি না"}
    )
    assert confirm.json()["status"] == "NOT_SURE"
    report = await client.post(
        "/api/v1/danger-signs",
        json={
            "patient_id": "p1",
            "answers": {"chest_pain": "no"},
            "daytime_report_id": report_id,
        },
    )
    assert report.json()["result"] == "Phone 999 now"


async def test_unconfirmed_report_forces_not_sure(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    report_id = await _make_report(client)
    report = await client.post(
        "/api/v1/danger-signs",
        json={
            "patient_id": "p1",
            "answers": {"chest_pain": "no"},
            "daytime_report_id": report_id,
        },
    )
    assert report.json()["result"] == "Phone 999 now"
    assert report.json()["confirmation_status"] == "PENDING_CONFIRMATION"


async def test_confirm_no_rejects_report(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    report_id = await _make_report(client)
    confirm = await client.post(
        f"/api/v1/daytime-report/{report_id}/confirm", json={"confirmation": "no"}
    )
    assert confirm.json()["status"] == "REJECTED"
    report = await client.post(
        "/api/v1/danger-signs",
        json={"patient_id": "p1", "answers": {}, "daytime_report_id": report_id},
    )
    assert report.json()["result"] == "Phone 999 now"


async def test_danger_signs_without_report_unchanged(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    report = await client.post(
        "/api/v1/danger-signs",
        json={
            "patient_id": "p1",
            "answers": {
                "chest_pain": "no",
                "trouble_breathing": "no",
                "sudden_weakness_or_slurred_speech": "no",
                "heavy_bleeding": "no",
                "head_injury_after_fall": "no",
                "cannot_be_woken": "no",
            },
        },
    )
    assert report.json()["result"] == "Offer a clinic visit"


async def test_confirm_missing_report_404(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    response = await client.post(
        "/api/v1/daytime-report/does-not-exist/confirm", json={"confirmation": "yes"}
    )
    assert response.status_code == 404


async def test_report_for_other_patient_rejected(
    wired: FakeStore, client: httpx.AsyncClient
) -> None:
    report_id = await _make_report(client)
    response = await client.post(
        "/api/v1/danger-signs",
        json={"patient_id": "other", "answers": {}, "daytime_report_id": report_id},
    )
    assert response.status_code == 422


async def test_sos_never_waits_for_speech_to_text() -> None:
    async def slow_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1.0)
        return httpx.Response(200, json={"text": "ঠিক", "confidence": 0.9})

    pipeline = make_pipeline(slow_handler)
    audio = bytearray(b"audio")
    asr_task = asyncio.create_task(pipeline.run(make_request(), audio))
    await asyncio.sleep(0)

    worker = Stage1Worker(bathroom_db_path=":memory:")
    start = time.monotonic()
    alert = worker.on_telemetry("t1", "p1", {"wristband_sos": True, "device_id": "wb-1"})
    elapsed = time.monotonic() - start

    assert alert is not None and alert.severity == "P1"
    assert elapsed < 0.5, "SOS classification must not wait for ASR"
    assert not asr_task.done(), "ASR is still in flight while SOS already fired"
    asr_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asr_task


def test_critical_path_never_imports_asr() -> None:
    critical = [
        ROOT / "services" / "gateway_stage1" / "stage1_worker.py",
        ROOT / "services" / "gateway_stage1" / "policy_engine.py",
        ROOT / "services" / "gateway_safety_gate" / "local_safety_gate.py",
        ROOT / "services" / "gateway_safety_gate" / "gsm_failover.py",
    ]
    for path in critical:
        text = path.read_text(encoding="utf-8").lower()
        assert "voice_asr" not in text, f"{path.name} must not import the ASR pipeline"
        assert "daytime_report" not in text
        assert "whisper" not in text
