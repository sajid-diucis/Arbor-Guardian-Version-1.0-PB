from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiomqtt
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

DEFAULT_INGEST_URL = "http://localhost:8000/api/v1/ingest"
DEFAULT_TELEMETRY_ORIGIN = "EDGE_MQTT"
SIGNATURE_HEADER = "X-Payload-Signature"
HTTP_TIMEOUT_S = 10.0


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def make_telemetry_message(tenant: str, patient: str, device: str) -> dict[str, Any]:
    now = utcnow_iso()
    return {
        "timestamp": now,
        "device_id": device,
        "tenant": tenant,
        "patient": patient,
        "session_mode": "ATTENDED_DAYTIME",
        "bed_present": False,
        "temp_c": 30.5,
        "humidity_pct": 75.0,
        "noise_db": 42.0,
        "acoustic_event": "none",
        "wristband_battery_pct": 100,
        "wristband_fall_detected": False,
        "wristband_sos": False,
    }


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def generate_runtime_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def public_key_pem(key: ec.EllipticCurvePrivateKey) -> str:
    return (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )


def sign_payload(key: ec.EllipticCurvePrivateKey, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(canonical_json(payload)).digest()
    return base64.b64encode(key.sign(digest, ec.ECDSA(hashes.SHA256()))).decode("ascii")


def make_signed_payload(
    tenant: str, patient: str, device: str, seq_no: int, *, telemetry_origin: str
) -> dict[str, Any]:
    return {
        "timestamp": utcnow_iso(),
        "device_id": device,
        "tenant_id": tenant,
        "patient_id": patient,
        "telemetry_origin": telemetry_origin,
        "seq_no": seq_no,
        "simulated": True,
        "session_mode": "ATTENDED_DAYTIME",
        "bed_present": False,
        "temp_c": 30.5,
        "humidity_pct": 75.0,
        "privacy_paused": False,
        "event_type": "wellness",
        "severity": "P4",
    }


def write_registry(
    path: str | Path,
    device: str,
    tenant: str,
    patient: str,
    public_pem: str,
    telemetry_origin: str,
) -> None:
    registry = {
        device: {
            "public_key_pem": public_pem,
            "patient_id": patient,
            "tenant_id": tenant,
            "telemetry_origin": telemetry_origin,
        }
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")


async def post_signed(
    client: httpx.AsyncClient, url: str, payload: dict[str, Any], signature: str
) -> httpx.Response:
    return await client.post(
        url,
        content=canonical_json(payload),
        headers={"Content-Type": "application/json", SIGNATURE_HEADER: signature},
    )


async def run_signed_once(
    url: str,
    tenant: str,
    patient: str,
    device: str,
    key: ec.EllipticCurvePrivateKey,
    seq_no: int,
    telemetry_origin: str,
) -> int:
    payload = make_signed_payload(
        tenant, patient, device, seq_no, telemetry_origin=telemetry_origin
    )
    signature = sign_payload(key, payload)
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S) as client:
        response = await post_signed(client, url, payload, signature)
    print(f"[{utcnow_iso()}] signed ingest seq_no={seq_no} -> {response.status_code}")
    print(response.text)
    return 0 if response.status_code == 202 else 1


async def run_signed(
    url: str,
    tenant: str,
    patient: str,
    device: str,
    key: ec.EllipticCurvePrivateKey,
    seq_start: int,
    interval: float,
    telemetry_origin: str,
) -> None:
    seq_no = seq_start
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S) as client:
        while True:
            payload = make_signed_payload(
                tenant, patient, device, seq_no, telemetry_origin=telemetry_origin
            )
            signature = sign_payload(key, payload)
            response = await post_signed(client, url, payload, signature)
            print(
                f"[{utcnow_iso()}] signed ingest seq_no={seq_no} -> {response.status_code} "
                f"{response.text}"
            )
            seq_no += 1
            await asyncio.sleep(interval)


async def run(
    host: str, port: int, tenant: str, patient: str, device: str, interval: float
) -> None:
    async with aiomqtt.Client(hostname=host, port=port) as client:
        topic = f"v1/{tenant}/{patient}/telemetry/canonical"
        while True:
            payload = make_telemetry_message(tenant, patient, device)
            await client.publish(topic, json.dumps(payload, sort_keys=True))
            print(f"[{utcnow_iso()}] published HIL telemetry -> {topic}")
            await asyncio.sleep(interval)


async def run_once(host: str, port: int, tenant: str, patient: str, device: str) -> None:
    async with aiomqtt.Client(hostname=host, port=port) as client:
        topic = f"v1/{tenant}/{patient}/telemetry/canonical"
        payload = make_telemetry_message(tenant, patient, device)
        await client.publish(topic, json.dumps(payload, sort_keys=True))
        print(json.dumps(payload, sort_keys=True))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Arbor Guardian HIL telemetry simulator")
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--patient", default="p1")
    parser.add_argument("--device", default="esp32s3-dhaka-bed-001")
    parser.add_argument("--once", action="store_true", help="publish a single sample and exit")
    parser.add_argument("--interval", type=float, default=60.0)
    parser.add_argument(
        "--signed",
        action="store_true",
        help="POST ECDSA-signed telemetry to the ingestion service instead of MQTT",
    )
    parser.add_argument(
        "--ingest-url",
        default=os.getenv("INGEST_URL", DEFAULT_INGEST_URL),
        help="ingestion endpoint used with --signed",
    )
    parser.add_argument(
        "--seq-start", type=int, default=1, help="first seq_no for --signed (raised per message)"
    )
    parser.add_argument(
        "--telemetry-origin",
        default=DEFAULT_TELEMETRY_ORIGIN,
        help="telemetry_origin claimed in signed payloads and the registry entry",
    )
    parser.add_argument(
        "--registry-out",
        default="",
        help="write a device_registry.json with the runtime public key for --signed",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.signed:
        key = generate_runtime_key()
        if args.registry_out:
            write_registry(
                args.registry_out,
                args.device,
                args.tenant,
                args.patient,
                public_key_pem(key),
                args.telemetry_origin,
            )
            print(f"wrote runtime registry -> {args.registry_out}")
        if args.once:
            raise SystemExit(
                asyncio.run(
                    run_signed_once(
                        args.ingest_url,
                        args.tenant,
                        args.patient,
                        args.device,
                        key,
                        args.seq_start,
                        args.telemetry_origin,
                    )
                )
            )
        asyncio.run(
            run_signed(
                args.ingest_url,
                args.tenant,
                args.patient,
                args.device,
                key,
                args.seq_start,
                args.interval,
                args.telemetry_origin,
            )
        )
        return
    if args.once:
        asyncio.run(
        run_once(args.host, args.port, args.tenant, args.patient, args.device)
    )
        return
    asyncio.run(run(args.host, args.port, args.tenant, args.patient, args.device, args.interval))


if __name__ == "__main__":
    main()
