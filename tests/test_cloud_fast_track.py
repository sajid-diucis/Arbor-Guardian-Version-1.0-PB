from __future__ import annotations

import asyncio
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

CLOUD = Path(__file__).resolve().parents[1] / "services" / "cloud_fast_track"
sys.path.insert(0, str(CLOUD))

from actuation_worker import ActuationWorker, MockTelecomAdapter  # noqa: E402
from cloud_safety_gate import (  # noqa: E402
    ActuationTokenError,
    CloudSafetyGate,
    ConsentStore,
    LocalPEMSigner,
    WormAuditLog,
    generate_p256_keypair,
    sign_payload,
)
from fast_track_api import (  # noqa: E402
    DeviceRegistry,
    FastTrackDispatcher,
)

POLICY_HASH = "sha256:test-cloud"


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def set(self, key: str, value: Any, nx: bool = False, ex: int | None = None) -> Any:
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def incr(self, key: str) -> int:
        value = int(self.data.get(key, 0)) + 1
        self.data[key] = value
        return value

    async def exists(self, *keys: str) -> int:
        return sum(1 for key in keys if key in self.data)


class FakeIncidentStore:
    def __init__(self) -> None:
        self.upserted: list[dict[str, Any]] = []
        self.acked: list[tuple[str, str, str]] = []
        self.escalated: list[str] = []

    async def upsert(self, **kwargs: Any) -> None:
        self.upserted.append(kwargs)

    async def mark_acked(self, incident_id: str, channel: str, responder_tier: str) -> None:
        self.acked.append((incident_id, channel, responder_tier))

    async def set_escalated(self, incident_id: str) -> None:
        self.escalated.append(incident_id)


class FakeMqtt:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        self.published.append((topic, payload))


@dataclass
class Harness:
    dispatcher: FastTrackDispatcher
    store: FakeIncidentStore
    redis: FakeRedis
    cloud_gate: CloudSafetyGate
    signer: LocalPEMSigner
    audit: WormAuditLog
    worker: ActuationWorker
    telecom: MockTelecomAdapter
    mqtt: FakeMqtt


def make_harness(
    tmp_path: Path,
    *,
    telecom: MockTelecomAdapter | None = None,
    timeout_s: float = 1.0,
    fanout_defer: bool = False,
) -> Harness:
    telecom = telecom or MockTelecomAdapter()
    redis_client = FakeRedis()
    private_pem, public_pem = generate_p256_keypair()
    signer = LocalPEMSigner(private_pem)
    audit = WormAuditLog(tmp_path / "worm_audit.jsonl")
    consent_store = ConsentStore(redis_client, None)
    cloud_gate = CloudSafetyGate(
        policy_hash=POLICY_HASH,
        signer=signer,
        public_key_pem=public_pem,
        audit=audit,
        consent_store=consent_store,
    )
    device_registry = DeviceRegistry(static_keys={"hub-1": public_pem})
    store = FakeIncidentStore()
    worker = ActuationWorker(
        telecom=telecom,
        public_key_pem=public_pem,
        redis_client=redis_client,
        escalation_timeout_s=timeout_s,
        tier1_numbers=["+880100"],
        tier1_alternate_numbers=["+880111"],
        tier2_numbers=["+880200"],
        tier3_recipients=["+447700"],
        escalation_callback=store.set_escalated,
    )
    mqtt = FakeMqtt()
    dispatcher = FastTrackDispatcher(
        policy_hash=POLICY_HASH,
        device_registry=device_registry,
        cloud_gate=cloud_gate,
        incident_store=store,
        redis_client=redis_client,
        actuation_worker=worker,
        mqtt_publisher=mqtt,
        fanout_defer=fanout_defer,
    )
    return Harness(
        dispatcher, store, redis_client, cloud_gate, signer, audit, worker, telecom, mqtt
    )


def base_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "incident_id": uuid.uuid4().hex,
        "event_id": uuid.uuid4().hex,
        "tenant": "t1",
        "device_id": "hub-1",
        "patient_id": "p-1",
        "severity": "P1",
        "code": "P1_ESCALATION",
        "policy_hash": POLICY_HASH,
        "provenance": "DETERMINISTIC_EDGE_GATE",
        "offline_dispatched": False,
    }
    payload.update(overrides)
    return payload


def signed_headers(harness: Harness, payload: dict[str, Any]) -> dict[str, str]:
    return {
        "x-device-id": "hub-1",
        "x-signature-ecdsa-p256": sign_payload(harness.signer, payload),
        "x-policy-hash": POLICY_HASH,
    }


@pytest.mark.asyncio
async def test_valid_p1_fast_track_fans_out_all_tiers_parallel(tmp_path) -> None:
    telecom = MockTelecomAdapter(delay_s=0.04)
    harness = make_harness(tmp_path, telecom=telecom, fanout_defer=False)
    payload = base_payload()
    start = time.monotonic()
    result = await harness.dispatcher.fast_track(payload, signed_headers(harness, payload))
    elapsed = time.monotonic() - start

    assert result.status_code == 202
    assert result.body["cloud_dispatched"] is True
    assert elapsed < 0.5
    kinds = {event["kind"] for event in telecom.events}
    assert {
        "voice_call",
        "send_whatsapp",
        "send_action_card",
        "send_local_sms",
        "send_situational_brief",
    } <= kinds
    assert harness.store.upserted[-1]["cloud_dispatched"] is True
    assert harness.store.upserted[-1]["offline_dispatched"] is False


@pytest.mark.asyncio
async def test_tampered_or_missing_actuation_token_rejected(tmp_path) -> None:
    harness = make_harness(tmp_path)
    token_payload, token_signature = harness.cloud_gate.issue_actuation_token(
        incident_id="inc-1",
        patient_id="p-1",
        severity="P1",
        policy_hash=POLICY_HASH,
    )

    tampered = dict(token_payload)
    tampered["severity"] = "P3"
    with pytest.raises(ActuationTokenError):
        await harness.worker.fan_out_incident(tampered, token_signature)

    with pytest.raises(ActuationTokenError):
        await harness.worker.fan_out_incident(token_payload, "")

    assert harness.telecom.events == []


@pytest.mark.asyncio
async def test_offline_dispatched_logs_worm_and_makes_zero_telecom_calls(tmp_path) -> None:
    harness = make_harness(tmp_path, fanout_defer=False)
    payload = base_payload(offline_dispatched=True)
    result = await harness.dispatcher.fast_track(payload, signed_headers(harness, payload))

    assert result.status_code == 202
    assert result.body["cloud_dial_suppressed"] is True
    assert harness.telecom.events == []
    assert harness.store.upserted[-1]["offline_dispatched"] is True
    assert harness.store.upserted[-1]["cloud_dispatched"] is False
    assert "OFFLINE_GSM_SYNC_DEDUP" in (tmp_path / "worm_audit.jsonl").read_text()


@pytest.mark.asyncio
async def test_dtmf_ack_cancels_escalation_and_publishes_mqtt(tmp_path) -> None:
    harness = make_harness(tmp_path, timeout_s=0.05, fanout_defer=False)
    payload = base_payload()
    incident_id = payload["incident_id"]
    await harness.dispatcher.fast_track(payload, signed_headers(harness, payload))

    result = await harness.dispatcher.ack(incident_id, "TWILIO_DTMF_1", "TIER_1")
    assert result.status_code == 200
    await asyncio.sleep(0.12)

    assert harness.store.escalated == []
    assert harness.redis.data[f"incident:acked:{incident_id}"] == "1"
    assert harness.store.acked == [(incident_id, "TWILIO_DTMF_1", "TIER_1")]
    assert any(topic.endswith("/safety/incident_ack") for topic, _payload in harness.mqtt.published)


@pytest.mark.asyncio
async def test_missing_ack_escalates_alternate_tier1_and_tier3(tmp_path) -> None:
    harness = make_harness(tmp_path, timeout_s=0.03, fanout_defer=False)
    payload = base_payload()
    incident_id = payload["incident_id"]
    await harness.dispatcher.fast_track(payload, signed_headers(harness, payload))
    before = len(harness.telecom.events)

    await asyncio.sleep(0.12)

    new_events = harness.telecom.events[before:]
    assert any(
        event["kind"] == "voice_call" and event.get("number") == "+880111" for event in new_events
    )
    assert any(
        event["kind"] == "send_situational_brief" and "ESCALATED_90S" in event.get("message", "")
        for event in new_events
    )
    assert harness.store.escalated == [incident_id]


@pytest.mark.asyncio
async def test_rejected_alert_can_be_corrected_and_dispatch_succeeds(tmp_path) -> None:
    harness = make_harness(tmp_path, fanout_defer=False)
    event_id = "evt-correct-me"
    incident_id = "inc-correct-me"
    bad = base_payload(event_id=event_id, incident_id=incident_id, provenance="")
    first = await harness.dispatcher.fast_track(bad, signed_headers(harness, bad))
    assert first.status_code == 403

    correct = base_payload(
        event_id=event_id,
        incident_id=incident_id,
        provenance="DETERMINISTIC_EDGE_GATE",
    )
    second = await harness.dispatcher.fast_track(correct, signed_headers(harness, correct))
    assert second.status_code == 202
    assert second.body["cloud_dispatched"] is True
    assert harness.store.upserted[-1]["cloud_dispatched"] is True
