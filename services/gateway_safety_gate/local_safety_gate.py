from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiomqtt
import httpx
from crypto_signer import ECDSASigner, LocalPEMSigner, canonical_json, sign_payload
from gsm_failover import GammuSIM7600Driver, GSMFailoverService, MockGSMDriver
from wal_outbox import WalOutbox

log = logging.getLogger("gateway.safety_gate")

TOPIC_CLASSIFIED = "v1/+/+/safety/classified"
TOPIC_INCIDENT_ACK = "v1/+/+/safety/incident_ack"

WAV_ALERT_ID = "alert_dispatched_bn"
WAV_ALERT_TRANSCRIPT = "Arbor Guardian অ্যালার্ট পাঠিয়েছে, পরিবারকে কল করা হয়েছে"
WAV_CHECK_ID = "gentle_check_bn"
WAV_CHECK_TRANSCRIPT = "আপনি কি ঠিক আছেন? সাহায্য লাগলে বলুন"


@dataclass
class HandleResult:
    incident_id: str
    wav_published: bool = False
    cloud_acked: bool = False
    offline_dispatched: bool = False
    gsm_triggered: bool = False


class PolicyMismatchError(RuntimeError):
    pass


DownlinkPublisher = Callable[[str, dict[str, Any]], Awaitable[None]]


async def _noop_publisher(topic: str, payload: dict[str, Any]) -> None:
    return None


class LocalSafetyGate:
    def __init__(
        self,
        *,
        signer: ECDSASigner,
        outbox: WalOutbox,
        gsm: GSMFailoverService,
        policy_hash: str,
        cloud_fast_track_url: str,
        wan_timeout_s: float = 2.0,
        httpx_transport: httpx.AsyncBaseTransport | None = None,
        downlink_publisher: DownlinkPublisher | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.signer = signer
        self.outbox = outbox
        self.gsm = gsm
        self.policy_hash = policy_hash
        self.cloud_fast_track_url = cloud_fast_track_url.rstrip("/")
        self.wan_timeout_s = wan_timeout_s
        self.httpx_transport = httpx_transport
        self.downlink_publisher = downlink_publisher or _noop_publisher
        self.clock = clock

    async def _publish_wav(self, tenant: str, device: str, wav_id: str, transcript: str) -> None:
        topic = f"v1/{tenant}/{device}/downlink/wav"
        payload = {"wav_id": wav_id, "transcript": transcript}
        await self.downlink_publisher(topic, payload)

    async def handle_envelope(self, topic: str, payload: dict[str, Any]) -> HandleResult:
        parts = topic.split("/")
        if len(parts) < 4:
            raise ValueError(f"unexpected topic: {topic}")
        tenant, device = parts[1], parts[2]

        if payload.get("policy_hash") != self.policy_hash:
            log.critical("policy hash mismatch on classified envelope; fail closed")
            raise PolicyMismatchError("SAFETY_POLICY_HASH mismatch")

        severity = str(payload.get("severity", "P4"))
        code = str(payload.get("code", ""))
        event_id = str(payload.get("event_id", uuid.uuid4().hex))
        incident_id = str(uuid.uuid4())
        incident = {
            "incident_id": incident_id,
            "event_id": event_id,
            "tenant": tenant,
            "device_id": device,
            "severity": severity,
            "code": code,
            "policy_hash": self.policy_hash,
        }
        signature = sign_payload(self.signer, incident)
        self.outbox.insert(
            incident_id=incident_id,
            event_id=event_id,
            severity=severity,
            policy_hash=self.policy_hash,
            payload_json=canonical_json(incident).decode("utf-8"),
            ecdsa_sig_b64=signature,
        )

        result = HandleResult(incident_id=incident_id)
        if severity in ("P1", "P2"):
            await self._publish_wav(tenant, device, WAV_ALERT_ID, WAV_ALERT_TRANSCRIPT)
            result.wav_published = True
        elif code == "P2_CHECK":
            await self._publish_wav(tenant, device, WAV_CHECK_ID, WAV_CHECK_TRANSCRIPT)
            result.wav_published = True

        if severity not in ("P1", "P2"):
            return result

        if await self._post_fast_track(device, incident, signature):
            self.outbox.mark_cloud_acked(incident_id)
            result.cloud_acked = True
            return result

        self.outbox.mark_offline_dispatched(incident_id)
        result.offline_dispatched = True
        self.gsm.dispatch_offline(incident_id)
        result.gsm_triggered = True
        return result

    async def _post_fast_track(self, device: str, incident: dict[str, Any], signature: str) -> bool:
        url = f"{self.cloud_fast_track_url}/api/v1/fast-track"
        headers = {
            "X-Device-Id": device,
            "X-Signature-ECDSA-P256": signature,
            "X-Policy-Hash": self.policy_hash,
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.wan_timeout_s, transport=self.httpx_transport
            ) as client:
                response = await client.post(url, json=incident, headers=headers)
                return response.status_code == 202
        except (httpx.TimeoutException, httpx.TransportError):
            return False

    async def handle_ack(self, topic: str, payload: dict[str, Any]) -> None:
        incident_id = str(payload.get("incident_id", ""))
        if not incident_id:
            return
        self.outbox.mark_ack_status(incident_id, "ACK_CLOUD")
        self.gsm.ack(incident_id)

    async def wan_recovery_once(self) -> int:
        synced = 0
        for row in self.outbox.list_unsynced():
            incident = json.loads(row["payload_json"])
            incident["offline_dispatched"] = True
            signature = sign_payload(self.signer, incident)
            device_id = str(incident.get("device_id", ""))
            if await self._post_fast_track(device_id, incident, signature):
                self.outbox.mark_synced(row["incident_id"])
                synced += 1
        return synced

    async def _wan_recovery_loop(self) -> None:
        while True:
            await asyncio.sleep(15)
            try:
                await self.wan_recovery_once()
            except Exception:
                log.exception("WAN recovery pass failed")

    async def _gsm_poll_loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            pending = self.outbox.list_pending_gsm()
            incident_ids = [row["incident_id"] for row in pending]
            if incident_ids and self.gsm.poll_inbound_once_for(incident_ids):
                for incident_id in incident_ids:
                    self.outbox.mark_ack_status(incident_id, "ACK_SMS_1")

    async def run(self) -> None:
        host = os.getenv("MQTT_HOST", "localhost")
        port = int(os.getenv("MQTT_PORT", "1883"))
        async with aiomqtt.Client(hostname=host, port=port) as client:
            await client.subscribe(TOPIC_CLASSIFIED)
            await client.subscribe(TOPIC_INCIDENT_ACK)
            tasks = [
                asyncio.create_task(self._wan_recovery_loop()),
                asyncio.create_task(self._gsm_poll_loop()),
            ]
            try:
                async for message in client.messages:
                    topic = str(message.topic)
                    raw = message.payload.decode("utf-8", errors="replace")
                    try:
                        payload = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if topic.endswith("/safety/incident_ack"):
                        await self.handle_ack(topic, payload)
                    else:
                        await self.handle_envelope(topic, payload)
            finally:
                for task in tasks:
                    task.cancel()


def build_gate() -> LocalSafetyGate:
    key_path = os.getenv("SAFETY_GATE_KEY_PEM_PATH", "")
    private_key_pem = (
        Path(key_path).read_text(encoding="utf-8")
        if key_path
        else os.getenv("SAFETY_GATE_KEY_PEM", "")
    )
    if private_key_pem:
        signer: ECDSASigner = LocalPEMSigner(private_key_pem)
    else:
        # Docker/HIL dev mode: unsigned key injection is blocked at hash check.
        from cryptography.hazmat.primitives.asymmetric import ec

        key = ec.generate_private_key(ec.SECP256R1())
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            NoEncryption,
            PrivateFormat,
        )

        private_key_pem = key.private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        ).decode("utf-8")
        signer = LocalPEMSigner(private_key_pem)
    gsm_driver: Any = (
        GammuSIM7600Driver(os.getenv("GSM_DEVICE", "/dev/ttyUSB2"))
        if os.getenv("GSM_ENABLED", "0") == "1"
        else MockGSMDriver()
    )
    gsm = GSMFailoverService(
        driver=gsm_driver,
        tier1_number=os.getenv("GSM_TIER1_NUMBER", ""),
        tier2_number=os.getenv("GSM_TIER2_NUMBER", ""),
        authorized_responders={
            item.strip()
            for item in os.getenv("GSM_AUTHORIZED_RESPONDERS", "").split(",")
            if item.strip()
        },
    )
    outbox = WalOutbox(os.getenv("GATEWAY_OUTBOX_DB", "data/gateway_outbox.sqlite"))
    return LocalSafetyGate(
        signer=signer,
        outbox=outbox,
        gsm=gsm,
        policy_hash=os.getenv("SAFETY_POLICY_HASH", "sha256:dev"),
        cloud_fast_track_url=os.getenv("CLOUD_FAST_TRACK_URL", "http://localhost:8080"),
        wan_timeout_s=float(os.getenv("WAN_TIMEOUT_S", "2.0")),
    )


async def main() -> None:
    await build_gate().run()


if __name__ == "__main__":
    asyncio.run(main())
