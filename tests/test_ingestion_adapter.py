from __future__ import annotations

import base64
import hashlib
import sys
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from ingestion_adapter import (  # noqa: E402
    DeviceRecord,
    DeviceRegistry,
    IngestionAdapter,
    IngestionConfigError,
    IngestionSettings,
    RedisConsentBackend,
    canonical_json,
)

DEVICE_ID = "esp32s3-dhaka-bed-001"


def make_keypair() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return private_pem, public_pem


def sign_payload(private_pem: str, payload: dict[str, Any]) -> str:
    key = serialization.load_pem_private_key(private_pem.encode("utf-8"), password=None)
    digest = hashlib.sha256(canonical_json(payload)).digest()
    return base64.b64encode(key.sign(digest, ec.ECDSA(hashes.SHA256()))).decode("ascii")


class FakeDedup:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> Any:
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


class FakeConsent:
    def __init__(self, status: str = "ACTIVE") -> None:
        self.status_by_patient: dict[str, str] = {"p1": status}

    async def status(self, patient_id: str) -> str:
        return self.status_by_patient.get(patient_id, "ACTIVE")


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    async def publish(self, topic: str, payload: str) -> None:
        self.published.append((topic, payload))


def base_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "device_id": DEVICE_ID,
        "patient_id": "p1",
        "tenant_id": "t1",
        "telemetry_origin": "EDGE_MQTT",
        "event_id": "evt-1",
        "seq_no": 1,
        "event_type": "wellness",
        "severity": "P4",
        "privacy_paused": False,
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def harness() -> tuple[IngestionAdapter, FakeDedup, FakeConsent, FakePublisher, str]:
    private_pem, public_pem = make_keypair()
    record = DeviceRecord(
        device_id=DEVICE_ID,
        public_key_pem=public_pem,
        patient_id="p1",
        tenant_id="t1",
        telemetry_origin="EDGE_MQTT",
    )
    registry = DeviceRegistry({DEVICE_ID: record})
    dedup = FakeDedup()
    consent = FakeConsent("ACTIVE")
    publisher = FakePublisher()
    adapter = IngestionAdapter(
        registry=registry, consent=consent, dedup=dedup, publisher=publisher
    )
    return adapter, dedup, consent, publisher, private_pem


class MemoryRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.fail = False

    async def get(self, key: str) -> bytes | None:
        if self.fail:
            raise RuntimeError("redis down")
        value = self.data.get(key)
        return value.encode("utf-8") if value is not None else None

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> Any:
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True


class FakeConsentPool:
    def __init__(self, status: str | None = None, *, fail: bool = False) -> None:
        self.status = status
        self.fail = fail
        self.queries = 0

    def acquire(self) -> Any:
        pool = self

        class Conn:
            async def __aenter__(self) -> Conn:
                return self

            async def __aexit__(self, *_e: object) -> None:
                return None

            async def fetchrow(self, _query: str, *_a: object) -> Any:
                pool.queries += 1
                if pool.fail:
                    raise RuntimeError("postgres down")
                return {"consent_status": pool.status} if pool.status is not None else None

        return Conn()


class UnknownConsent:
    async def status(self, patient_id: str) -> str:
        return "UNKNOWN"


async def test_redis_consent_missing_key_reads_postgres_and_caches() -> None:
    redis = MemoryRedis()
    pool = FakeConsentPool("ACTIVE")
    backend = RedisConsentBackend(redis, pool)
    assert await backend.status("p1") == "ACTIVE"
    assert pool.queries == 1
    assert redis.data.get("consent:p1") == "ACTIVE"


async def test_redis_consent_missing_key_profiling_opt_out() -> None:
    redis = MemoryRedis()
    backend = RedisConsentBackend(redis, FakeConsentPool("PROFILING_OPT_OUT"))
    assert await backend.status("p1") == "PROFILING_OPT_OUT"
    assert redis.data.get("consent:p1") == "PROFILING_OPT_OUT"


async def test_redis_consent_missing_key_revoked() -> None:
    redis = MemoryRedis()
    backend = RedisConsentBackend(redis, FakeConsentPool("REVOKED"))
    assert await backend.status("p1") == "REVOKED"


async def test_redis_consent_missing_key_unknown_when_no_row() -> None:
    redis = MemoryRedis()
    backend = RedisConsentBackend(redis, FakeConsentPool(None))
    assert await backend.status("p1") == "UNKNOWN"


async def test_redis_consent_both_stores_down_unknown() -> None:
    redis = MemoryRedis()
    redis.fail = True
    backend = RedisConsentBackend(redis, FakeConsentPool("ACTIVE", fail=True))
    assert await backend.status("p1") == "UNKNOWN"


async def test_redis_consent_cache_is_refilled_under_30_seconds() -> None:
    redis = MemoryRedis()
    backend = RedisConsentBackend(redis, FakeConsentPool("ACTIVE"), ttl_s=30)
    assert await backend.status("p1") == "ACTIVE"


async def test_unknown_consent_blocks_routine_but_passes_acute(harness: Any) -> None:
    adapter, _dedup, _consent, publisher, private_pem = harness
    adapter.consent = UnknownConsent()
    routine = base_payload()
    result = await adapter.ingest(routine, sign_payload(private_pem, routine))
    assert result.status_code == 200
    assert result.body["suppressed"] is True
    assert not publisher.published

    acute = base_payload(event_id="evt-acute", severity="P1", event_type="sos")
    result = await adapter.ingest(acute, sign_payload(private_pem, acute))
    assert result.status_code == 202
def test_ingest_mode_rejects_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INGEST_MODE", "BOGUS")
    with pytest.raises(IngestionConfigError):
        IngestionSettings.from_env()


def test_blynyk_webhook_secret_min_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INGEST_MODE", "BLYNK_PROTOTYPE")
    monkeypatch.setenv("BLYNK_WEBHOOK_SECRET", "short")
    with pytest.raises(IngestionConfigError):
        IngestionSettings.from_env()


async def test_valid_routine_telemetry_publishes_and_commits(harness: Any) -> None:
    adapter, dedup, _consent, publisher, private_pem = harness
    payload = base_payload()
    signature = sign_payload(private_pem, payload)
    result = await adapter.ingest(payload, signature)
    assert result.status_code == 202
    assert len(publisher.published) == 1
    assert dedup.data.get("dedup:seq:esp32s3-dhaka-bed-001:1") == "1"


async def test_unregistered_device_rejected(harness: Any) -> None:
    adapter, _dedup, _consent, _publisher, private_pem = harness
    payload = base_payload(device_id="rogue-device")
    signature = sign_payload(private_pem, payload)
    result = await adapter.ingest(payload, signature)
    assert result.status_code == 403


async def test_identity_mismatch_rejected(harness: Any) -> None:
    adapter, _dedup, _consent, _publisher, private_pem = harness
    payload = base_payload(patient_id="other-patient")
    signature = sign_payload(private_pem, payload)
    result = await adapter.ingest(payload, signature)
    assert result.status_code == 403
    assert "identity mismatch" in result.body["error"]


async def test_invalid_signature_rejected(harness: Any) -> None:
    adapter, _dedup, _consent, _publisher, _private_pem = harness
    result = await adapter.ingest(base_payload(), "not-a-signature")
    assert result.status_code == 403


async def test_revoked_consent_rejects_even_acute(harness: Any) -> None:
    adapter, _dedup, consent, _publisher, private_pem = harness
    consent.status_by_patient["p1"] = "REVOKED"
    payload = base_payload(severity="P1", event_type="sos")
    result = await adapter.ingest(payload, sign_payload(private_pem, payload))
    assert result.status_code == 403


async def test_privacy_paused_suppresses_routine_but_allows_acute(harness: Any) -> None:
    adapter, dedup, _consent, publisher, private_pem = harness
    routine = base_payload(privacy_paused=True)
    result = await adapter.ingest(routine, sign_payload(private_pem, routine))
    assert result.status_code == 200
    assert result.body["suppressed"] is True
    assert not publisher.published

    acute = base_payload(
        event_id="evt-acute", severity="P1", event_type="sos", privacy_paused=True
    )
    result = await adapter.ingest(acute, sign_payload(private_pem, acute))
    assert result.status_code == 202
    assert len(publisher.published) == 1
    assert publisher.published[0][0].endswith("/events/acute")
    assert dedup.data.get("dedup:event:evt-acute") == "1"


async def test_profiling_opt_out_suppresses_routine_allows_acute(harness: Any) -> None:
    adapter, _dedup, consent, publisher, private_pem = harness
    consent.status_by_patient["p1"] = "PROFILING_OPT_OUT"
    routine = base_payload()
    result = await adapter.ingest(routine, sign_payload(private_pem, routine))
    assert result.status_code == 200
    assert result.body["suppressed"] is True
    assert not publisher.published

    acute = base_payload(event_id="evt-acute", severity="P1", event_type="sos")
    result = await adapter.ingest(acute, sign_payload(private_pem, acute))
    assert result.status_code == 202


async def test_acute_event_dedup_key(harness: Any) -> None:
    adapter, dedup, _consent, publisher, private_pem = harness
    payload = base_payload(severity="P1", event_type="sos")
    _result = await adapter.ingest(payload, sign_payload(private_pem, payload))
    result = await adapter.ingest(payload, sign_payload(private_pem, payload))
    assert result.status_code == 200
    assert result.body["suppressed"] is True
    assert len(publisher.published) == 1
    assert dedup.data.get("dedup:event:evt-1") == "1"


async def test_inflight_lock_returns_409(harness: Any) -> None:
    adapter, dedup, _consent, _publisher, private_pem = harness
    dedup.data["lock:dedup:event:evt-1"] = "1"
    payload = base_payload(severity="P1", event_type="sos")
    result = await adapter.ingest(payload, sign_payload(private_pem, payload))
    assert result.status_code == 409


async def test_severity_or_event_type_marks_acute(harness: Any) -> None:
    adapter, _dedup, _consent, publisher, private_pem = harness
    payload = base_payload(severity="P2", event_type="wellness")
    result = await adapter.ingest(payload, sign_payload(private_pem, payload))
    assert result.status_code == 202

    payload = base_payload(event_id="evt-2", event_type="sos")
    result = await adapter.ingest(payload, sign_payload(private_pem, payload))
    assert result.status_code == 202
    assert len(publisher.published) == 2
