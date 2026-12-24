from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "gateway_safety_gate"))
sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))

from common.consent import ConsentStore  # noqa: E402
from common.envelope import SafetyEnvelope  # noqa: E402
from crypto_signer import LocalPEMSigner  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from gsm_failover import GSMFailoverService, MockGSMDriver  # noqa: E402
from local_safety_gate import LocalSafetyGate, PolicyMismatchError  # noqa: E402
from sleep_session import SleepSessionTracker  # noqa: E402
from wal_outbox import WalOutbox  # noqa: E402

POLICY_HASH = "sha256:phase1"


def make_signer() -> LocalPEMSigner:
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    return LocalPEMSigner(pem)


async def ok_handler(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(202)


@pytest.mark.asyncio
async def test_p2_check_is_gentle_and_calls_nobody(tmp_path: Path) -> None:
    gsm = GSMFailoverService(MockGSMDriver(), tier1_number="+880100")
    cloud_calls: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        cloud_calls.append(request)
        return httpx.Response(202)

    played: list[tuple[str, dict]] = []

    async def record(topic: str, payload: dict) -> None:
        played.append((topic, payload))

    gate = LocalSafetyGate(
        signer=make_signer(),
        outbox=WalOutbox(tmp_path / "gate.sqlite"),
        gsm=gsm,
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        httpx_transport=httpx.MockTransport(handler),
        downlink_publisher=record,
    )
    result = await gate.handle_envelope(
        "v1/t1/p1/safety/classified",
        {
            "event_id": "evt-check-1",
            "severity": "P2",
            "code": "P2_CHECK",
            "reason": "nocturnal bathroom window exceeded",
            "policy_hash": POLICY_HASH,
            "tenant_id": "t1",
            "patient_id": "p1",
            "device_id": "bedroom-node-001",
            "gateway_id": "gw-1",
        },
    )
    assert result.wav_published
    assert cloud_calls == []
    assert gsm.driver.calls == []  # type: ignore[attr-defined]
    assert played and played[0][1]["transcript"].startswith("আপনি কি ঠিক আছেন")


def test_two_nights_create_distinct_episodes_and_recheck() -> None:
    tracker = SleepSessionTracker(now_fn=lambda: datetime(2026, 1, 1, 0, 0))
    tracker.now_fn = lambda: datetime(2026, 1, 1, 22, 0)
    tracker.observe("p1", True)
    tracker.now_fn = lambda: datetime(2026, 1, 1, 22, 30)
    session1 = tracker.observe("p1", True)
    assert session1.state == "IN_SESSION"
    tracker.now_fn = lambda: datetime(2026, 1, 1, 23, 0)
    empty = tracker.observe("p1", False)
    event_1 = empty.event_id
    assert empty.state == "ABSENT" and event_1

    tracker.now_fn = lambda: datetime(2026, 1, 1, 23, 20)
    tracker.observe("p1", True)
    tracker.now_fn = lambda: datetime(2026, 1, 2, 22, 0)
    tracker.observe("p1", True)
    tracker.now_fn = lambda: datetime(2026, 1, 2, 22, 30)
    tracker.observe("p1", True)
    tracker.now_fn = lambda: datetime(2026, 1, 2, 23, 0)
    next_empty = tracker.observe("p1", False)
    assert next_empty.state == "ABSENT"
    assert next_empty.event_id and next_empty.event_id != event_1


def test_daytime_bed_absence_does_not_start_an_episode() -> None:
    tracker = SleepSessionTracker(now_fn=lambda: datetime(2026, 1, 1, 12, 0))
    tracker.observe("p1", True)
    out = tracker.observe("p1", False)
    assert out.state == "AWAKE"
    assert out.event_id == ""
    assert tracker.dt_minutes("p1") == 0.0


def test_absence_timer_advances_without_new_messages() -> None:
    tracker = SleepSessionTracker(now_fn=lambda: datetime(2026, 1, 1, 22, 0))
    tracker.observe("p1", True)
    tracker.now_fn = lambda: datetime(2026, 1, 1, 22, 30)
    tracker.observe("p1", True)
    tracker.now_fn = lambda: datetime(2026, 1, 1, 23, 0)
    tracker.observe("p1", False)
    assert tracker.dt_minutes("p1", datetime(2026, 1, 1, 23, 10)) == 10.0


def test_same_event_id_updates_one_incident_in_outbox(tmp_path: Path) -> None:
    outbox = WalOutbox(tmp_path / "outbox.sqlite")
    incident_id = SafetyEnvelope.derive_incident_id(POLICY_HASH, "evt-1")
    outbox.insert_or_update(
        incident_id=incident_id,
        event_id="evt-1",
        severity="P2",
        policy_hash=POLICY_HASH,
        payload_json="{}",
        ecdsa_sig_b64="sig",
    )
    outbox.insert_or_update(
        incident_id=incident_id,
        event_id="evt-1",
        severity="P1",
        policy_hash=POLICY_HASH,
        payload_json="{}",
        ecdsa_sig_b64="sig",
    )
    row = outbox.get(incident_id)
    assert row is not None
    assert row["severity"] == "P1"
    assert row["event_id"] == "evt-1"


class _FakeConnection:
    def __init__(self, status: str) -> None:
        self.status = status

    async def fetchrow(self, _query: str, *_args: object) -> dict[str, Any]:
        return {"consent_status": self.status}


class _FakePool:
    def __init__(self, status: str) -> None:
        self.status = status

    def acquire(self) -> Any:
        class _Ctx:
            async def __aenter__(self_ctx: _Ctx) -> _FakeConnection:  # type: ignore[misc]
                return _FakeConnection(_pool.status)

            async def __aexit__(self_ctx: _Ctx, *exc: object) -> None:
                return None

        _pool = self
        return _Ctx()


@pytest.mark.asyncio
async def test_shared_consent_uses_postgres_truth_after_cache_restart() -> None:
    store = ConsentStore(redis_client=None, postgres_pool=_FakePool("REVOKED"))
    assert await store.status("p1") == "REVOKED"
    assert await store.profiling_blocked("p1") is True


def test_p1_critical_path_is_llm_free() -> None:
    critical_files = (
        ROOT / "services" / "gateway_stage1" / "stage1_worker.py",
        ROOT / "services" / "gateway_stage1" / "policy_engine.py",
        ROOT / "services" / "gateway_safety_gate" / "local_safety_gate.py",
        ROOT / "services" / "cloud_fast_track" / "fast_track_api.py",
        ROOT / "services" / "cloud_fast_track" / "actuation_worker.py",
    )
    for path in critical_files:
        text = path.read_text(encoding="utf-8").lower()
        for token in ("medgemma", "langgraph", "voice_asr", "vllm", "openai"):
            assert token not in text, f"{token} leakage in {path}"


@pytest.mark.asyncio
async def test_policy_hash_mismatch_fails_closed_before_any_side_effect(tmp_path: Path) -> None:
    played: list[tuple[str, dict]] = []

    async def record(topic: str, payload: dict) -> None:
        played.append((topic, payload))

    gate = LocalSafetyGate(
        signer=make_signer(),
        outbox=WalOutbox(tmp_path / "gate.sqlite"),
        gsm=GSMFailoverService(MockGSMDriver(), tier1_number="+880100"),
        policy_hash=POLICY_HASH,
        cloud_fast_track_url="http://cloud.test",
        downlink_publisher=record,
    )
    with pytest.raises(PolicyMismatchError):
        await gate.handle_envelope(
            "v1/t1/p1/safety/classified",
            {"event_id": "e1", "severity": "P1", "code": "P1", "policy_hash": "bad"},
        )
    assert played == []
