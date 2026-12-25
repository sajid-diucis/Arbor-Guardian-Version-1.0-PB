from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

GATE = Path(__file__).resolve().parents[1] / "services" / "gateway_safety_gate"
sys.path.insert(0, str(GATE))

from crypto_signer import LocalPEMSigner, canonical_json, sign_payload  # noqa: E402
from gsm_failover import GSMFailoverService, MockGSMDriver  # noqa: E402
from local_safety_gate import LocalSafetyGate, PolicyMismatchError  # noqa: E402
from wal_outbox import WalOutbox  # noqa: E402

POLICY_HASH = "sha256:test-gate"


def make_signer() -> LocalPEMSigner:
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    return LocalPEMSigner(pem)


def base_payload(**overrides: object) -> dict:
    payload = {
        "event_id": uuid.uuid4().hex,
        "severity": "P1",
        "code": "P1_ESCALATION",
        "policy_hash": POLICY_HASH,
    }
    payload.update(overrides)
    return payload


async def stall_handler(request: httpx.Request) -> httpx.Response:
    await asyncio.sleep(2.5)
    raise httpx.ReadTimeout("cloud fast-track stall", request=request)


async def fast_handler(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(202)


@pytest.mark.asyncio
async def test_wav_published_before_cloud_call_finishes(tmp_path) -> None:
    events: list[tuple[float, str, dict]] = []
    cloud_start: list[float] = []

    async def record_wav(topic: str, payload: dict) -> None:
        events.append((time.monotonic(), topic, payload))

    async def slow_capture(request: httpx.Request) -> httpx.Response:
        cloud_start.append(time.monotonic())
        await asyncio.sleep(2.5)
        raise httpx.ReadTimeout("cloud fast-track stall", request=request)

    gate = LocalSafetyGate(
        signer=make_signer(),
        outbox=WalOutbox(tmp_path / "gate.sqlite"),
        gsm=GSMFailoverService(MockGSMDriver(), tier1_number="+8801"),
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        wan_timeout_s=2.0,
        httpx_transport=httpx.MockTransport(slow_capture),
        downlink_publisher=record_wav,
    )
    before = time.monotonic()
    result = await gate.handle_envelope(
        "v1/t1/device1/safety/classified", base_payload()
    )
    assert result.wav_published
    assert result.offline_dispatched
    assert events and cloud_start
    assert events[0][0] < cloud_start[0]
    assert events[0][0] - before < 0.3


@pytest.mark.asyncio
async def test_http_202_fast_suppresses_gsm(tmp_path) -> None:
    driver = MockGSMDriver()
    gate = LocalSafetyGate(
        signer=make_signer(),
        outbox=WalOutbox(tmp_path / "gate.sqlite"),
        gsm=GSMFailoverService(driver, tier1_number="+8801", tier2_number="+8802"),
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        wan_timeout_s=2.0,
        httpx_transport=httpx.MockTransport(fast_handler),
    )
    result = await gate.handle_envelope(
        "v1/t1/device1/safety/classified", base_payload()
    )
    assert result.cloud_acked
    assert not result.offline_dispatched
    assert not result.gsm_triggered
    assert driver.calls == []
    assert driver.sent_sms == []
    row = gate.outbox.get(result.incident_id)
    assert row["cloud_acked"] == 1
    assert row["synced_to_cloud"] == 1
    assert row["offline_dispatched"] == 0


@pytest.mark.asyncio
async def test_cloud_stall_triggers_gsm_and_marks_offline(tmp_path) -> None:
    driver = MockGSMDriver()
    gate = LocalSafetyGate(
        signer=make_signer(),
        outbox=WalOutbox(tmp_path / "gate.sqlite"),
        gsm=GSMFailoverService(
            driver, tier1_number="+8801", tier2_number="+8802"
        ),
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        wan_timeout_s=2.0,
        httpx_transport=httpx.MockTransport(stall_handler),
    )
    result = await gate.handle_envelope(
        "v1/t1/device1/safety/classified", base_payload()
    )
    assert result.offline_dispatched and result.gsm_triggered
    assert driver.calls == ["+8801", "+8802"]
    assert len(driver.sent_sms) == 2
    assert "Arbor Guardian" in driver.sent_sms[0][1]
    row = gate.outbox.get(result.incident_id)
    assert row["offline_dispatched"] == 1
    assert row["offline_dispatch_ts"]


def test_inbound_sms_1_stops_redials() -> None:
    driver = MockGSMDriver()
    service = GSMFailoverService(
        driver,
        tier1_number="+8801",
        tier2_number="+8802",
        authorized_responders={"+88017"},
    )
    service.dispatch_offline("inc-1")
    calls_after_dispatch = len(driver.calls)
    assert service.redial("inc-1")
    assert len(driver.calls) == calls_after_dispatch + 2

    assert service.handle_inbound_sms(
        "+88017",
        "1",
        "inc-1",
        received_at="2026-01-01T03:05:00+00:00",
        incident_created_at="2026-01-01T03:00:00+00:00",
    )
    calls_before = len(driver.calls)
    assert not service.redial("inc-1")
    assert len(driver.calls) == calls_before


@pytest.mark.asyncio
async def test_wan_recovery_syncs_offline_dispatched_cleanly(tmp_path) -> None:
    captured: list[dict] = []

    async def capture_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(202)

    signer = make_signer()
    outbox = WalOutbox(tmp_path / "gate.sqlite")
    driver = MockGSMDriver()
    gate = LocalSafetyGate(
        signer=signer,
        outbox=outbox,
        gsm=GSMFailoverService(driver, tier1_number="+8801"),
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        wan_timeout_s=2.0,
        httpx_transport=httpx.MockTransport(capture_handler),
    )
    incident_id = str(uuid.uuid4())
    incident = {
        "incident_id": incident_id,
        "event_id": uuid.uuid4().hex,
        "tenant": "t1",
        "device_id": "device1",
        "severity": "P1",
        "code": "P1_ESCALATION",
        "policy_hash": POLICY_HASH,
    }
    outbox.insert(
        incident_id=incident_id,
        event_id=incident["event_id"],
        severity="P1",
        policy_hash=POLICY_HASH,
        payload_json=canonical_json(incident).decode("utf-8"),
        ecdsa_sig_b64=sign_payload(signer, incident),
    )
    outbox.mark_offline_dispatched(incident_id)

    synced = await gate.wan_recovery_once()
    assert synced == 1
    assert outbox.get(incident_id)["synced_to_cloud"] == 1
    assert captured[0]["offline_dispatched"] is True
    assert driver.calls == []


@pytest.mark.asyncio
async def test_policy_hash_mismatch_fails_closed(tmp_path) -> None:
    gate = LocalSafetyGate(
        signer=make_signer(),
        outbox=WalOutbox(tmp_path / "gate.sqlite"),
        gsm=GSMFailoverService(MockGSMDriver(), tier1_number="+8801"),
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        httpx_transport=httpx.MockTransport(fast_handler),
    )
    payload = base_payload(policy_hash="sha256:evil")
    with pytest.raises(PolicyMismatchError):
        await gate.handle_envelope("v1/t1/device1/safety/classified", payload)
