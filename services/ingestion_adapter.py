from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePublicKey
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

_SERVICES_ROOT = Path(__file__).resolve().parent
if str(_SERVICES_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICES_ROOT))

from common.consent import ConsentStore  # noqa: E402
from common.mqtt_tls import mqtt_tls_context  # noqa: E402

ALLOWED_INGEST_MODES = frozenset({"SIM_DIRECT", "BLYNK_PROTOTYPE", "PROD_MTLS_MQTT"})
ACUTE_EVENT_TYPES = frozenset(
    {"sos", "fall_detected", "bangla_help_kws", "acoustic_impact", "vocal_distress"}
)
DEDUP_LOCK_TTL_S = 15


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


class IngestionConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class IngestionSettings:
    mode: str = "SIM_DIRECT"
    blynk_webhook_secret: str = ""
    registry_path: Path = Path("device_registry.json")

    @classmethod
    def from_env(cls) -> IngestionSettings:
        mode = os.getenv("INGEST_MODE", "SIM_DIRECT").strip().upper()
        if mode not in ALLOWED_INGEST_MODES:
            raise IngestionConfigError(
                f"INGEST_MODE={mode} is invalid; expected one of {sorted(ALLOWED_INGEST_MODES)}"
            )
        secret = os.getenv("BLYNK_WEBHOOK_SECRET", "")
        if mode == "BLYNK_PROTOTYPE" and len(secret) < 32:
            raise IngestionConfigError(
                "BLYNK_PROTOTYPE requires BLYNK_WEBHOOK_SECRET with at least 32 chars"
            )
        return cls(
            mode=mode,
            blynk_webhook_secret=secret,
            registry_path=Path(os.getenv("DEVICE_REGISTRY_PATH", "device_registry.json")),
        )


@dataclass(frozen=True)
class DeviceRecord:
    device_id: str
    public_key_pem: str
    patient_id: str | None = None
    tenant_id: str | None = None
    telemetry_origin: str | None = None


class DeviceRegistry:
    """Registry of enrolled edge devices and their P-256 public keys."""

    def __init__(self, records: dict[str, DeviceRecord] | None = None) -> None:
        self._records = dict(records or {})

    @classmethod
    def from_json(cls, path: str | Path) -> DeviceRegistry:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        records: dict[str, DeviceRecord] = {}
        for device_id, entry in raw.items():
            records[str(device_id)] = DeviceRecord(
                device_id=str(device_id),
                public_key_pem=str(entry["public_key_pem"]),
                patient_id=_optional_str(entry.get("patient_id")),
                tenant_id=_optional_str(entry.get("tenant_id")),
                telemetry_origin=_optional_str(entry.get("telemetry_origin")),
            )
        return cls(records)

    def lookup(self, device_id: str) -> DeviceRecord | None:
        return self._records.get(device_id)


def _optional_str(value: object) -> str | None:
    return None if value is None else str(value)


def verify_payload_signature(
    payload: dict[str, Any], signature_b64: str, public_key_pem: str
) -> bool:
    try:
        key = cast(
            EllipticCurvePublicKey,
            serialization.load_pem_public_key(public_key_pem.encode("utf-8")),
        )
        digest = hashlib.sha256(canonical_json(payload)).digest()
        key.verify(base64.b64decode(signature_b64), digest, ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False


class DedupStore(Protocol):
    async def get(self, key: str) -> Any:
        ...

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> Any:
        ...

    async def delete(self, key: str) -> None:
        ...


class ConsentBackend(Protocol):
    async def status(self, patient_id: str) -> str:
        ...


class MessagePublisher(Protocol):
    async def publish(self, topic: str, payload: str) -> None:
        ...


class RedisDedupStore:
    def __init__(self, client: Any) -> None:
        self.client = client

    async def get(self, key: str) -> Any:
        return await self.client.get(key)

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> Any:
        return await self.client.set(key, value, nx=nx, ex=ex)

    async def delete(self, key: str) -> None:
        await self.client.delete(key)


class RedisConsentBackend:
    """PostgreSQL patient_consent is the source of truth; Redis is only a <=30s cache.

    A missing key or unavailable stores fail closed to UNKNOWN, never ACTIVE.
    """

    def __init__(self, client: Any, postgres_pool: Any | None = None) -> None:
        self.client = client
        self.store = ConsentStore(client, postgres_pool, ttl_s=30)
        self._pool_lock = asyncio.Lock()
        self._pool_retry_at = 0.0

    async def _ensure_postgres_pool(self) -> None:
        if self.store.postgres_pool is not None:
            return
        database_url = os.getenv("DATABASE_URL", "")
        if not database_url or time.monotonic() < self._pool_retry_at:
            return
        async with self._pool_lock:
            if self.store.postgres_pool is not None:
                return
            try:
                import asyncpg

                self.store.postgres_pool = await asyncpg.create_pool(
                    database_url, min_size=1, max_size=2, timeout=2
                )
            except Exception:
                self._pool_retry_at = time.monotonic() + 30.0

    async def status(self, patient_id: str) -> str:
        await self._ensure_postgres_pool()
        try:
            return await self.store.status(patient_id)
        except Exception:
            return "UNKNOWN"


class MqttPublisher:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port

    async def publish(self, topic: str, payload: str) -> None:
        import aiomqtt

        async with aiomqtt.Client(
            hostname=self.host, port=self.port, tls_context=mqtt_tls_context()
        ) as client:
            await client.publish(topic, payload=payload, qos=1)


@dataclass(frozen=True)
class IngestResult:
    status_code: int
    body: dict[str, Any]


class IngestionAdapter:
    """Fail-closed ingestion: verify identity, consent, then dedup and publish."""

    def __init__(
        self,
        *,
        registry: DeviceRegistry,
        consent: ConsentBackend,
        dedup: DedupStore,
        publisher: MessagePublisher,
        acute_event_types: frozenset[str] = ACUTE_EVENT_TYPES,
    ) -> None:
        self.registry = registry
        self.consent = consent
        self.dedup = dedup
        self.publisher = publisher
        self.acute_event_types = acute_event_types

    async def ingest(self, payload: dict[str, Any], signature: str) -> IngestResult:
        device_id = str(payload.get("device_id", ""))
        patient_id = str(payload.get("patient_id", ""))
        tenant_id = str(payload.get("tenant_id", ""))
        telemetry_origin = str(payload.get("telemetry_origin", ""))
        if not device_id or not patient_id or not tenant_id or not telemetry_origin:
            return IngestResult(
                403,
                {"error": "missing device_id, patient_id, tenant_id, or telemetry_origin"},
            )

        record = self.registry.lookup(device_id)
        if record is None:
            return IngestResult(403, {"error": "unregistered device"})

        for field, expected in (
            ("patient_id", record.patient_id),
            ("tenant_id", record.tenant_id),
            ("telemetry_origin", record.telemetry_origin),
        ):
            if expected is not None and str(payload.get(field)) != expected:
                return IngestResult(
                    403, {"error": f"{field} identity mismatch"}
                )

        if not signature or not verify_payload_signature(
            payload, signature, record.public_key_pem
        ):
            return IngestResult(403, {"error": "payload signature invalid"})

        consent_status = (await self.consent.status(patient_id)).upper()
        if consent_status == "REVOKED":
            return IngestResult(403, {"error": "consent is REVOKED"})

        acute = self._is_acute(payload)
        privacy_paused = bool(payload.get("privacy_paused", False))
        if not acute and (
            privacy_paused or consent_status in {"PROFILING_OPT_OUT", "UNKNOWN"}
        ):
            return IngestResult(
                200,
                {
                    "suppressed": True,
                    "reason": (
                        "privacy_paused, PROFILING_OPT_OUT, or unknown consent "
                        "suppresses routine telemetry"
                    ),
                },
            )

        return await self._dedup_and_publish(payload, device_id, patient_id, tenant_id, acute)

    def _is_acute(self, payload: dict[str, Any]) -> bool:
        severity = str(payload.get("severity", "")).upper()
        event_type = str(payload.get("event_type", "")).lower()
        return severity in {"P1", "P2"} or event_type in self.acute_event_types

    async def _dedup_and_publish(
        self,
        payload: dict[str, Any],
        device_id: str,
        patient_id: str,
        tenant_id: str,
        acute: bool,
    ) -> IngestResult:
        event_id = str(payload.get("event_id", ""))
        seq_no = payload.get("seq_no")
        if acute and not event_id:
            return IngestResult(400, {"error": "acute events require event_id"})
        if not acute and seq_no is None:
            return IngestResult(400, {"error": "routine telemetry requires seq_no"})

        seq_no_int = int(str(seq_no)) if not acute else 0
        done_key = (
            f"dedup:event:{event_id}"
            if acute
            else f"dedup:seq:{device_id}:{seq_no_int}"
        )
        lock_key = f"lock:{done_key}"
        acquired = await self.dedup.set(lock_key, "1", nx=True, ex=DEDUP_LOCK_TTL_S)
        if not acquired:
            return IngestResult(409, {"error": "in-flight duplicate", "key": done_key})
        topic = (
            f"v1/{tenant_id}/{patient_id}/events/acute"
            if acute
            else f"v1/{tenant_id}/{patient_id}/telemetry/canonical"
        )
        try:
            if await self.dedup.get(done_key) is not None:
                await self.dedup.delete(lock_key)
                return IngestResult(200, {"suppressed": True, "reason": "duplicate"})
            await self.publisher.publish(topic, canonical_json(payload).decode("utf-8"))
        except Exception:
            await self.dedup.delete(lock_key)
            raise
        await self.dedup.set(done_key, "1")
        await self.dedup.delete(lock_key)
        return IngestResult(
            202, {"accepted": True, "acute": acute, "topic": topic, "dedup_key": done_key}
        )


def build_adapter(
    settings: IngestionSettings,
    *,
    consent: ConsentBackend | None = None,
    dedup: DedupStore | None = None,
    publisher: MessagePublisher | None = None,
) -> IngestionAdapter:
    registry = DeviceRegistry.from_json(settings.registry_path)
    if consent is None or dedup is None:
        import redis.asyncio as redis

        client = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
        consent = consent or RedisConsentBackend(client)
        dedup = dedup or RedisDedupStore(client)
    publisher = publisher or MqttPublisher(
        os.getenv("MQTT_HOST", "localhost"), int(os.getenv("MQTT_PORT", "1883"))
    )
    return IngestionAdapter(registry=registry, consent=consent, dedup=dedup, publisher=publisher)


def create_app(adapter: IngestionAdapter, settings: IngestionSettings) -> Any:
    app = FastAPI(title="Arbor Guardian Ingestion Adapter", version="3.6.0")
    app.state.adapter = adapter
    app.state.settings = settings

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "ingest_mode": settings.mode}

    @app.post("/api/v1/ingest")
    async def ingest(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except json.JSONDecodeError:
            return JSONResponse({"error": "invalid JSON"}, status_code=400)
        signature = request.headers.get("X-Payload-Signature", "")
        result = await adapter.ingest(payload, signature)
        return JSONResponse(result.body, status_code=result.status_code)

    @app.post("/webhook/blynk")
    async def blynk(request: Request) -> JSONResponse:
        if settings.mode != "BLYNK_PROTOTYPE":
            return JSONResponse({"error": "BLYNK_PROTOTYPE is not enabled"}, status_code=400)
        supplied_secret = request.headers.get("X-Blynk-Secret") or request.query_params.get(
            "secret", ""
        )
        if not hmac.compare_digest(supplied_secret, settings.blynk_webhook_secret):
            return JSONResponse({"error": "invalid Blynk webhook secret"}, status_code=401)
        try:
            payload = await request.json()
        except json.JSONDecodeError:
            return JSONResponse({"error": "invalid JSON"}, status_code=400)
        signature = request.headers.get("X-Payload-Signature", "")
        result = await adapter.ingest(payload, signature)
        return JSONResponse(result.body, status_code=result.status_code)

    return app


def create_runtime_app() -> Any:
    settings = IngestionSettings.from_env()
    adapter = build_adapter(settings)
    return create_app(adapter, settings)


def main() -> None:
    import uvicorn

    port = int(os.getenv("INGEST_PORT", "8000"))
    uvicorn.run(create_runtime_app(), host="0.0.0.0", port=port)  # noqa: S104


if __name__ == "__main__":
    main()
