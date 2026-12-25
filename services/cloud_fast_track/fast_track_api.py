from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiomqtt
import asyncpg
import redis.asyncio as redis
import uvicorn
from actuation_worker import ActuationWorker, build_telecom_from_env
from cloud_safety_gate import (
    CloudSafetyGate,
    ConsentRevokedError,
    ConsentStore,
    LocalPEMSigner,
    PolicyMismatchError,
    ProvenanceError,
    WormAuditLog,
    generate_p256_keypair,
    verify_detached,
)
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

_SERVICES_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICES_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICES_ROOT))

from common.mqtt_tls import mqtt_tls_context  # noqa: E402

log = logging.getLogger("cloud.fast_track")

ACK_CHANNELS = {"TWILIO_DTMF_1", "APP", "WHATSAPP"}
ACK_TIERS = {"TIER_1", "TIER_2"}
TIMESTAMP_SKEW_ALLOWED_S = 300.0

_SEQ_LUA = """
local current = redis.call('GET', KEYS[1])
if not current or tonumber(ARGV[1]) > tonumber(current) then
  redis.call('SET', KEYS[1], ARGV[1])
  return 1
end
return 0
"""


def _now_utc() -> datetime:
    return datetime.now(UTC)


class StaleSequenceError(RuntimeError):
    pass


@dataclass(frozen=True)
class DispatchResult:
    status_code: int
    body: dict[str, Any]


@dataclass
class CloudSettings:
    safety_policy_hash: str = "sha256:dev"
    database_url: str = "postgresql://arbor:arbor@localhost:5432/arbor"
    redis_url: str = "redis://localhost:6379/0"
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    telecom_mode: str = "MOCK"
    escalation_timeout_s: float = 90.0
    signer_key_pem: str = ""
    audit_log_path: str = "data/worm_audit.jsonl"
    tier1_numbers: str = ""
    tier1_alternate_numbers: str = ""
    tier2_numbers: str = ""
    tier3_recipients: str = ""

    @classmethod
    def from_env(cls) -> CloudSettings:
        return cls(
            safety_policy_hash=os.getenv("SAFETY_POLICY_HASH", "sha256:dev"),
            database_url=os.getenv("DATABASE_URL", "postgresql://arbor:arbor@localhost:5432/arbor"),
            redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            mqtt_host=os.getenv("MQTT_HOST", "localhost"),
            mqtt_port=int(os.getenv("MQTT_PORT", "1883")),
            telecom_mode=os.getenv("TELECOM_MODE", "MOCK"),
            escalation_timeout_s=float(os.getenv("ESCALATION_TIMEOUT_SECONDS", "90")),
            signer_key_pem=os.getenv("CLOUD_GATE_KEY_PEM", ""),
            audit_log_path=os.getenv("AUDIT_LOG_PATH", "data/worm_audit.jsonl"),
            tier1_numbers=os.getenv("TIER1_NUMBERS", ""),
            tier1_alternate_numbers=os.getenv("TIER1_ALTERNATE_NUMBERS", ""),
            tier2_numbers=os.getenv("TIER2_NUMBERS", ""),
            tier3_recipients=os.getenv("TIER3_RECIPIENTS", ""),
        )


class DeviceRegistry:
    def __init__(
        self,
        static_keys: dict[str, str] | None = None,
        pg_pool: asyncpg.Pool | None = None,
    ) -> None:
        self.static_keys = static_keys or {}
        self.pg_pool = pg_pool

    async def public_key(self, device_id: str) -> str | None:
        if device_id in self.static_keys:
            return self.static_keys[device_id]
        if self.pg_pool is not None:
            async with self.pg_pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT public_key_pem FROM device_registry WHERE device_id = $1",
                    device_id,
                )
            if row is not None:
                return str(row["public_key_pem"])
        return None


class IncidentStore:
    def __init__(self, pg_pool: asyncpg.Pool | None = None) -> None:
        self.pg_pool = pg_pool

    async def upsert(
        self,
        *,
        incident_id: str,
        event_id: str,
        tenant_id: str,
        patient_id: str,
        severity: str,
        policy_hash: str,
        offline_dispatched: bool,
        cloud_dispatched: bool,
    ) -> None:
        if self.pg_pool is None:
            return
        async with self.pg_pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO safety_incidents (
                    incident_id, event_id, tenant_id, patient_id, severity,
                    policy_hash, offline_dispatched, cloud_dispatched, created_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT (incident_id) DO UPDATE SET
                    event_id = EXCLUDED.event_id,
                    tenant_id = EXCLUDED.tenant_id,
                    patient_id = EXCLUDED.patient_id,
                    severity = EXCLUDED.severity,
                    policy_hash = EXCLUDED.policy_hash,
                    offline_dispatched = EXCLUDED.offline_dispatched,
                    cloud_dispatched = EXCLUDED.cloud_dispatched
                """,
                incident_id,
                event_id,
                tenant_id,
                patient_id,
                severity,
                policy_hash,
                offline_dispatched,
                cloud_dispatched,
                _now_utc(),
            )

    async def mark_acked(self, incident_id: str, channel: str, responder_tier: str) -> None:
        if self.pg_pool is None:
            return
        async with self.pg_pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE safety_incidents
                   SET ack_status = $2, acked_at = $3
                 WHERE incident_id = $1
                """,
                incident_id,
                f"ACK_{channel}",
                _now_utc(),
            )

    async def set_escalated(self, incident_id: str) -> None:
        if self.pg_pool is None:
            return
        async with self.pg_pool.acquire() as conn:
            await conn.execute(
                "UPDATE safety_incidents SET ack_status = 'ESCALATED_90S' WHERE incident_id = $1",
                incident_id,
            )


class MqttAckPublisher:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        async with aiomqtt.Client(
            hostname=self.host, port=self.port, tls_context=mqtt_tls_context()
        ) as client:
            await client.publish(topic, payload=json.dumps(payload), qos=1)


class AckRequest(BaseModel):
    channel: str
    responder_tier: str
    tenant: str = ""
    patient_id: str = ""


class FastTrackDispatcher:
    def __init__(
        self,
        *,
        policy_hash: str,
        device_registry: DeviceRegistry,
        cloud_gate: CloudSafetyGate,
        incident_store: IncidentStore,
        redis_client: Any,
        actuation_worker: ActuationWorker | None = None,
        mqtt_publisher: Any | None = None,
        fanout_defer: bool = True,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.policy_hash = policy_hash
        self.device_registry = device_registry
        self.cloud_gate = cloud_gate
        self.incident_store = incident_store
        self.redis = redis_client
        self.actuation_worker = actuation_worker
        self.mqtt_publisher = mqtt_publisher
        self.fanout_defer = fanout_defer
        self.clock = clock

    async def _setnx(self, key: str, value: str) -> bool:
        result = await self.redis.set(key, value, nx=True)
        return result is True

    async def _enforce_seq_no(self, tenant: str, event_id: str, seq_no: int | None) -> int:
        key = f"incident:seq:{tenant}:{event_id}"
        if seq_no is None:
            return int(await self.redis.incr(key))
        try:
            accepted = int(await self.redis.eval(_SEQ_LUA, 1, key, str(seq_no)))
        except AttributeError:
            current = await self.redis.get(key)
            if current is not None and int(seq_no) <= int(current):
                raise StaleSequenceError("non-monotonic seq_no") from None
            await self.redis.set(key, str(seq_no))
            accepted = 1
        if not accepted:
            raise StaleSequenceError("non-monotonic seq_no")
        return accepted

    async def fast_track(
        self, payload: dict[str, Any], headers: dict[str, str] | None = None
    ) -> DispatchResult:
        headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        incident_id = str(payload.get("incident_id", ""))
        event_id = str(payload.get("event_id", ""))
        tenant = str(payload.get("tenant", ""))
        gateway_id = str(
            payload.get("gateway_id")
            or payload.get("gateway")
            or headers.get("x-device-id")
            or payload.get("device_id")
            or ""
        )
        device_id = str(payload.get("device_id") or headers.get("x-device-id", ""))
        patient_id = str(payload.get("patient_id") or device_id)
        signature = headers.get("x-signature-ecdsa-p256", "")

        missing = not (gateway_id and device_id and signature and incident_id and event_id)
        if missing:
            return DispatchResult(
                401, {"error": "missing gateway/device identity, signature, or id"}
            )

        supplied_hash = payload.get("policy_hash") or headers.get("x-policy-hash")
        if supplied_hash != self.policy_hash:
            self.cloud_gate.audit_rejection(
                {"action": "REJECT_POLICY_MISMATCH", "incident_id": incident_id}
            )
            return DispatchResult(403, {"error": "policy hash mismatch"})

        public_key_pem = await self.device_registry.public_key(gateway_id)
        if public_key_pem is None:
            public_key_pem = await self.device_registry.public_key(device_id)
        if public_key_pem is None or not verify_detached(payload, signature, public_key_pem):
            self.cloud_gate.audit_rejection(
                {"action": "REJECT_SIGNATURE_INVALID", "incident_id": incident_id}
            )
            return DispatchResult(401, {"error": "gateway signature invalid"})

        device_ts = payload.get("device_ts")
        if device_ts is not None:
            try:
                skew = abs(self.clock() - float(device_ts))
            except (TypeError, ValueError):
                return DispatchResult(400, {"error": "device_ts malformed"})
            if skew > TIMESTAMP_SKEW_ALLOWED_S:
                return DispatchResult(400, {"error": "device timestamp skew too large"})

        if await self.redis.get(f"incident:dedup:{incident_id}") is not None:
            return DispatchResult(
                202,
                {"cloud_dial_suppressed": True, "duplicate": True, "incident_id": incident_id},
            )

        try:
            await self._enforce_seq_no(tenant, event_id, payload.get("seq_no"))
        except StaleSequenceError:
            return DispatchResult(409, {"error": "non-monotonic seq_no"})

        if payload.get("offline_dispatched") is True:
            if not await self._setnx(f"incident:dedup:{incident_id}", "1"):
                return DispatchResult(202, {"cloud_dial_suppressed": True, "duplicate": True})
            dispatched_key = f"incident:dispatched:{tenant}:{event_id}"
            if not await self._setnx(dispatched_key, "1"):
                return DispatchResult(202, {"cloud_dial_suppressed": True, "duplicate": True})
            await self.incident_store.upsert(
                incident_id=incident_id,
                event_id=event_id,
                tenant_id=tenant,
                patient_id=patient_id,
                severity=str(payload.get("severity", "P1")),
                policy_hash=self.policy_hash,
                offline_dispatched=True,
                cloud_dispatched=False,
            )
            self.cloud_gate.audit_rejection(
                {
                    "action": "OFFLINE_GSM_SYNC_DEDUP",
                    "incident_id": incident_id,
                    "event_id": event_id,
                }
            )
            return DispatchResult(202, {"cloud_dial_suppressed": True})

        try:
            await self.cloud_gate.validate_dispatch(payload)
        except (PolicyMismatchError, ProvenanceError, ConsentRevokedError) as exc:
            self.cloud_gate.audit_rejection(
                {"action": "REJECT_GATE", "incident_id": incident_id, "reason": str(exc)}
            )
            return DispatchResult(403, {"error": str(exc)})

        if not await self._setnx(f"incident:dedup:{incident_id}", "1"):
            return DispatchResult(202, {"cloud_dial_suppressed": True, "duplicate": True})
        dispatched_key = f"incident:dispatched:{tenant}:{event_id}"
        if not await self._setnx(dispatched_key, "1"):
            return DispatchResult(202, {"cloud_dial_suppressed": True, "duplicate": True})

        severity = str(payload.get("severity", ""))
        token_payload, token_signature = self.cloud_gate.issue_actuation_token(
            incident_id=incident_id,
            patient_id=patient_id,
            severity=severity,
            policy_hash=self.policy_hash,
        )
        await self.incident_store.upsert(
            incident_id=incident_id,
            event_id=event_id,
            tenant_id=tenant,
            patient_id=patient_id,
            severity=severity,
            policy_hash=self.policy_hash,
            offline_dispatched=False,
            cloud_dispatched=True,
        )
        await self.redis.set(
            f"incident:meta:{incident_id}",
            json.dumps({"tenant": tenant, "patient_id": patient_id}),
        )
        if self.actuation_worker is not None:
            if self.fanout_defer:
                asyncio.create_task(
                    self.actuation_worker.fan_out_incident(token_payload, token_signature)
                )
            else:
                await self.actuation_worker.fan_out_incident(token_payload, token_signature)
        return DispatchResult(
            202,
            {
                "accepted": True,
                "incident_id": incident_id,
                "cloud_dispatched": True,
                "cloud_dial_suppressed": False,
            },
        )

    async def ack(
        self,
        incident_id: str,
        channel: str,
        responder_tier: str,
        tenant: str = "",
        patient_id: str = "",
    ) -> DispatchResult:
        channel = channel.upper()
        responder_tier = responder_tier.upper()
        if channel not in ACK_CHANNELS:
            return DispatchResult(400, {"error": "invalid channel"})
        if responder_tier not in ACK_TIERS:
            return DispatchResult(400, {"error": "invalid responder_tier"})

        meta_raw = await self.redis.get(f"incident:meta:{incident_id}")
        if meta_raw is None and not (tenant and patient_id):
            return DispatchResult(404, {"error": "incident metadata not found"})
        if meta_raw is not None:
            if isinstance(meta_raw, (bytes, bytearray)):
                meta_raw = meta_raw.decode("utf-8")
            meta = json.loads(meta_raw)
            tenant = str(meta.get("tenant", tenant))
            patient_id = str(meta.get("patient_id", patient_id))

        await self.redis.set(f"incident:acked:{incident_id}", "1")
        await self.incident_store.mark_acked(incident_id, channel, responder_tier)
        topic = f"v1/{tenant}/{patient_id}/safety/incident_ack"
        if self.mqtt_publisher is not None:
            await self.mqtt_publisher.publish(
                topic,
                {
                    "incident_id": incident_id,
                    "channel": channel,
                    "responder_tier": responder_tier,
                },
            )
        self.cloud_gate.audit_rejection(
            {
                "action": "INCIDENT_ACK",
                "incident_id": incident_id,
                "channel": channel,
                "responder_tier": responder_tier,
            }
        )
        return DispatchResult(
            200,
            {
                "incident_id": incident_id,
                "ack_status": f"ACK_{channel}",
                "responder_tier": responder_tier,
            },
        )


def _split_numbers(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def create_app(
    dispatcher: FastTrackDispatcher | None = None,
    lifespan: Any = None,
) -> FastAPI:
    app = FastAPI(
        title="Arbor Guardian Cloud Fast-Track",
        version="3.6.0",
        lifespan=lifespan,
    )
    if dispatcher is not None:
        app.state.dispatcher = dispatcher

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "cloud_fast_track"}

    @app.post("/api/v1/fast-track")
    async def fast_track(request: Request) -> JSONResponse:
        dispatcher_obj: FastTrackDispatcher = app.state.dispatcher
        try:
            payload = await request.json()
        except json.JSONDecodeError:
            return JSONResponse({"error": "invalid JSON"}, status_code=400)
        result = await dispatcher_obj.fast_track(payload, dict(request.headers))
        return JSONResponse(result.body, status_code=result.status_code)

    @app.post("/api/v1/incidents/{incident_id}/ack")
    async def incident_ack(incident_id: str, ack: AckRequest) -> JSONResponse:
        dispatcher_obj: FastTrackDispatcher = app.state.dispatcher
        result = await dispatcher_obj.ack(
            incident_id, ack.channel, ack.responder_tier, ack.tenant, ack.patient_id
        )
        return JSONResponse(result.body, status_code=result.status_code)

    return app


def build_runtime() -> FastAPI:
    settings = CloudSettings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
        redis_client = redis.from_url(settings.redis_url, decode_responses=True)
        if settings.signer_key_pem:
            private_pem = settings.signer_key_pem
        else:
            private_pem, generated_public = generate_p256_keypair()
        signer = LocalPEMSigner(private_pem)
        from cryptography.hazmat.primitives import serialization

        public_key_pem = (
            serialization.load_pem_private_key(private_pem.encode("utf-8"), password=None)
            .public_key()
            .public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("utf-8")
        )
        audit = WormAuditLog(settings.audit_log_path)
        consent_store = ConsentStore(redis_client, pool)
        cloud_gate = CloudSafetyGate(
            policy_hash=settings.safety_policy_hash,
            signer=signer,
            public_key_pem=public_key_pem,
            audit=audit,
            consent_store=consent_store,
        )
        device_registry = DeviceRegistry(pg_pool=pool)
        incident_store = IncidentStore(pool)
        worker = ActuationWorker(
            telecom=build_telecom_from_env(),
            public_key_pem=public_key_pem,
            redis_client=redis_client,
            escalation_timeout_s=settings.escalation_timeout_s,
            tier1_numbers=_split_numbers(settings.tier1_numbers),
            tier1_alternate_numbers=_split_numbers(settings.tier1_alternate_numbers),
            tier2_numbers=_split_numbers(settings.tier2_numbers),
            tier3_recipients=_split_numbers(settings.tier3_recipients),
            escalation_callback=incident_store.set_escalated,
            explanation_url=os.getenv("EVENT_EXPLANATION_URL", ""),
        )
        mqtt_publisher = MqttAckPublisher(settings.mqtt_host, settings.mqtt_port)
        app.state.dispatcher = FastTrackDispatcher(
            policy_hash=settings.safety_policy_hash,
            device_registry=device_registry,
            cloud_gate=cloud_gate,
            incident_store=incident_store,
            redis_client=redis_client,
            actuation_worker=worker,
            mqtt_publisher=mqtt_publisher,
            fanout_defer=True,
        )
        try:
            yield
        finally:
            await pool.close()
            await redis_client.aclose()

    return create_app(lifespan=lifespan)


def main() -> None:
    app = build_runtime()
    port = int(os.getenv("CLOUD_FAST_TRACK_PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)  # noqa: S104


if __name__ == "__main__":
    main()
