from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
for extra in (
    str(ROOT),
    str(ROOT / "services" / "gateway_stage1"),
    str(ROOT / "services" / "gateway_safety_gate"),
    str(ROOT / "services" / "cloud_fast_track"),
    str(ROOT / "services" / "ai_governance"),
):
    if extra not in sys.path:
        sys.path.insert(0, extra)

from actuation_worker import ActuationWorker, MockTelecomAdapter  # noqa: E402
from cloud_safety_gate import (  # noqa: E402
    CloudSafetyGate,
    LocalPEMSigner,
    generate_p256_keypair,
    sign_payload,
)
from cloud_safety_gate import ConsentStore as CloudConsentStore  # noqa: E402
from cloud_safety_gate import WormAuditLog as CloudWormAuditLog  # noqa: E402
from fairness_audit import SubgroupFairnessAuditor, balanced_synthetic_cohorts  # noqa: E402
from fast_track_api import DeviceRegistry, FastTrackDispatcher  # noqa: E402
from governance_api import ConsentStore, WormAuditLog, create_app  # noqa: E402
from gsm_failover import GSMFailoverService, InboundSMS, MockGSMDriver  # noqa: E402
from langgraph_agent import SecurityViolationError, ensure_allowable_severity  # noqa: E402
from local_safety_gate import LocalSafetyGate  # noqa: E402
from policy_engine import GatewayState, PolicyEngine  # noqa: E402
from wal_outbox import WalOutbox  # noqa: E402

POLICY_HASH = "sha256:test-e2e"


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


def make_p256() -> tuple[LocalPEMSigner, str]:
    private_pem, public_pem = generate_p256_keypair()
    return LocalPEMSigner(private_pem), public_pem


def base_payload(incident_id: str | None = None) -> dict[str, Any]:
    return {
        "incident_id": incident_id or uuid.uuid4().hex,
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


@pytest.mark.asyncio
async def test_scenario_1_warm_dhaka_night_daily_digest_zero_calls(tmp_path) -> None:
    engine = PolicyEngine(POLICY_HASH)
    state = GatewayState(
        device_id="d1",
        bed_present=True,
        session_mode="NOCTURNAL",
        temp_c=30.5,
        humidity_pct=70.0,
        seven_day_norm_c=30.0,
    )
    alert = engine.classify(state, now=datetime(2026, 6, 1, 3, 0, tzinfo=UTC))
    assert alert is not None
    assert alert.severity == "P4"
    assert alert.code == "ENV_HEAT_DIGEST"
    assert alert.voice is False
    assert alert.sms is False


@pytest.mark.asyncio
async def test_scenario_2_nocturnal_bathroom_exit_p2_check_then_p1(tmp_path) -> None:
    engine = PolicyEngine(POLICY_HASH)
    now = datetime(2026, 6, 2, 2, 30, tzinfo=UTC)
    p2 = engine.classify(
        GatewayState(
            device_id="bed1",
            bed_present=False,
            session_mode="NOCTURNAL",
            dt_min=13.0,
            t_i95_min=15.0,
            acoustic_event="none",
        ),
        now=now,
    )
    assert p2 is not None
    assert p2.code == "P2_CHECK"

    p1 = engine.classify(
        GatewayState(
            device_id="bed1",
            bed_present=False,
            session_mode="NOCTURNAL",
            dt_min=21.0,
            t_i95_min=15.0,
            acoustic_event="none",
            p2_check_answered=False,
        ),
        now=now,
    )
    assert p1 is not None
    assert p1.code == "P1_ESCALATION"


@pytest.mark.asyncio
async def test_scenario_3_online_fast_track_fanout_and_dtmf_ack(tmp_path) -> None:
    signer, public_pem = make_p256()
    telecom = MockTelecomAdapter(delay_s=0.005)
    redis_client = FakeRedis()
    audit = CloudWormAuditLog(tmp_path / "worm.jsonl")
    cloud = CloudSafetyGate(
        policy_hash=POLICY_HASH,
        signer=signer,
        public_key_pem=public_pem,
        audit=audit,
        consent_store=CloudConsentStore(redis_client, None),
    )
    store = FakeIncidentStore()
    mqtt = FakeMqtt()
    worker = ActuationWorker(
        telecom=telecom,
        public_key_pem=public_pem,
        redis_client=redis_client,
        escalation_timeout_s=10.0,
        tier1_numbers=["+880100"],
        tier1_alternate_numbers=["+880111"],
        tier2_numbers=["+880200"],
        tier3_recipients=["+447700"],
        escalation_callback=store.set_escalated,
    )
    dispatcher = FastTrackDispatcher(
        policy_hash=POLICY_HASH,
        device_registry=DeviceRegistry(static_keys={"hub-1": public_pem}),
        cloud_gate=cloud,
        incident_store=store,
        redis_client=redis_client,
        actuation_worker=worker,
        mqtt_publisher=mqtt,
        fanout_defer=False,
    )
    payload = base_payload()
    started = asyncio.get_running_loop().time()
    result = await dispatcher.fast_track(
        payload,
        {
            "x-device-id": "hub-1",
            "x-signature-ecdsa-p256": sign_payload(signer, payload),
            "x-policy-hash": POLICY_HASH,
        },
    )
    elapsed = asyncio.get_running_loop().time() - started
    assert result.status_code == 202
    assert elapsed < 2.0
    kinds = {event["kind"] for event in telecom.events}
    assert {
        "voice_call",
        "send_whatsapp",
        "send_action_card",
        "send_local_sms",
        "send_situational_brief",
    } <= kinds
    assert store.upserted[-1]["cloud_dispatched"] is True

    ack = await dispatcher.ack(payload["incident_id"], "TWILIO_DTMF_1", "TIER_1")
    assert ack.status_code == 200
    assert redis_client.data[f"incident:acked:{payload['incident_id']}"] == "1"
    assert any(topic.endswith("/safety/incident_ack") for topic, _ in mqtt.published)


@pytest.mark.asyncio
async def test_scenario_4_wan_partition_gsm_failover_and_recovery_no_duplicate(tmp_path) -> None:
    signer, _public_pem = make_p256()
    outbox = WalOutbox(tmp_path / "gate.sqlite")
    driver = MockGSMDriver()
    gsm = GSMFailoverService(
        driver,
        tier1_number="+8801",
        tier2_number="+8802",
        authorized_responders={"+88017"},
    )

    async def stall_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(2.5)
        raise httpx.ReadTimeout("cloud stall", request=request)

    gate = LocalSafetyGate(
        signer=signer,
        outbox=outbox,
        gsm=gsm,
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        wan_timeout_s=2.0,
        httpx_transport=httpx.MockTransport(stall_handler),
    )
    payload = {
        "event_id": uuid.uuid4().hex,
        "severity": "P1",
        "code": "P1_ESCALATION",
        "policy_hash": POLICY_HASH,
    }
    result = await gate.handle_envelope("v1/t1/device1/safety/classified", payload)
    assert result.offline_dispatched and result.gsm_triggered
    assert driver.calls == ["+8801", "+8802"]
    assert len(driver.sent_sms) == 2
    row = outbox.get(result.incident_id)
    assert row["offline_dispatched"] == 1

    reply_ts = datetime.now(UTC).isoformat()
    driver.inbound.append(InboundSMS("+88017", "1", reply_ts))
    assert gsm.poll_inbound_once_for(
        [result.incident_id],
        incident_created_at={result.incident_id: str(row["created_at"])},
    )
    outbox.mark_ack_status(result.incident_id, "ACK_SMS_1")

    captured: list[dict[str, Any]] = []

    async def capture_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(202)

    recovery_gate = LocalSafetyGate(
        signer=signer,
        outbox=outbox,
        gsm=gsm,
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        wan_timeout_s=2.0,
        httpx_transport=httpx.MockTransport(capture_handler),
    )
    synced = await recovery_gate.wan_recovery_once()
    assert synced == 1
    assert captured and captured[0]["offline_dispatched"] is True
    assert len(driver.calls) == 2


@pytest.mark.asyncio
async def test_scenario_5_consent_revocation_blocks_and_audits(tmp_path) -> None:
    redis_client = FakeRedis()
    store = ConsentStore(redis_client=redis_client)
    audit = WormAuditLog(tmp_path / "governance_audit.jsonl")
    app = create_app(store=store, audit=audit)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/api/v1/consent/p-1",
            json={
                "elder_consent_recorded_at": "2026-06-01T09:00:00Z",
                "guardian_cosign_recorded_at": "2026-06-01T09:01:00Z",
                "profiling_opt_out": False,
            },
        )
        before = await client.get("/api/v1/consent/p-1")
        assert before.status_code == 200
        await client.post("/api/v1/consent/p-1/revoke")
        after = await client.get("/api/v1/consent/p-1")
        assert after.status_code == 403
    audit_text = (tmp_path / "governance_audit.jsonl").read_text()
    assert "CONSENT_RECORDED" in audit_text
    assert "CONSENT_REVOKED" in audit_text


@pytest.mark.asyncio
async def test_scenario_6_langgraph_guard_and_fairness_parity(tmp_path) -> None:
    ensure_allowable_severity("P4")
    with pytest.raises(SecurityViolationError):
        ensure_allowable_severity("P1")
    auditor = SubgroupFairnessAuditor()
    report = auditor.audit(balanced_synthetic_cohorts())
    assert report["max_subgroup_gap"] <= 0.05
