from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from typing import Any

import aiomqtt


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
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.once:
        asyncio.run(
        run_once(args.host, args.port, args.tenant, args.patient, args.device)
    )
        return
    asyncio.run(run(args.host, args.port, args.tenant, args.patient, args.device, args.interval))


if __name__ == "__main__":
    main()
