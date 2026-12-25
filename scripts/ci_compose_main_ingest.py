#!/usr/bin/env python3
"""CI driver: the main docker-compose.yml must accept routine telemetry end to end.

Starts postgres/redis/mosquitto/ingestion from docker-compose.yml, registers a
runtime device key, then checks: signed routine telemetry is accepted and
published to MQTT, a repeat is deduplicated, and a tampered payload is rejected.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import aiomqtt
import httpx

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "docker-compose.yml"
INGEST_URL = "http://localhost:8001/api/v1/ingest"
HEALTH_URL = "http://localhost:8001/health"
DEVICE = "esp32s3-dhaka-bed-001"
TENANT = "t1"
PATIENT = "p1"


def load_simulator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "hil_simulator", ROOT / "simulator" / "hil_simulator.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load simulator/hil_simulator.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compose(*args: str) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError("docker not found on PATH")
    return subprocess.run(  # noqa: S603
        [docker, "compose", "-f", str(COMPOSE_FILE), *args],
        check=True,
        capture_output=True,
        text=True,
    )


async def wait_for_health(timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(timeout=5.0) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(HEALTH_URL)
                if response.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(2.0)
    raise RuntimeError("ingestion /health never became ready")


async def collect_telemetry(messages: list[dict[str, Any]], ready: asyncio.Event) -> None:
    async with aiomqtt.Client(hostname="localhost", port=1883) as client:
        await client.subscribe("v1/+/+/telemetry/canonical")
        ready.set()
        async for message in client.messages:
            payload = json.loads(message.payload)
            if isinstance(payload, dict):
                messages.append(payload)


async def run_checks(sim: Any) -> None:
    key = sim.generate_runtime_key()
    registry_path = ROOT / "device_registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registry[DEVICE] = {
        "public_key_pem": sim.public_key_pem(key),
        "patient_id": PATIENT,
        "tenant_id": TENANT,
        "telemetry_origin": "EDGE_MQTT",
    }
    registry_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")

    compose("up", "-d", "--build", "postgres", "redis", "mosquitto", "ingestion")
    await wait_for_health(240.0)

    messages: list[dict[str, Any]] = []
    ready = asyncio.Event()
    collector = asyncio.create_task(collect_telemetry(messages, ready))
    await asyncio.wait_for(ready.wait(), timeout=30.0)

    accepted_seq = 0
    payload: dict[str, Any] = {}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            deadline = time.monotonic() + 180.0
            seq = 1
            while time.monotonic() < deadline:
                payload = sim.make_signed_payload(
                    TENANT, PATIENT, DEVICE, seq, telemetry_origin="EDGE_MQTT"
                )
                signature = sim.sign_payload(key, payload)
                response = await sim.post_signed(client, INGEST_URL, payload, signature)
                if response.status_code == 202:
                    accepted_seq = seq
                    break
                if response.status_code == 200 and response.json().get("suppressed"):
                    seq += 1
                    await asyncio.sleep(3.0)
                    continue
                raise RuntimeError(
                    f"unexpected ingest response {response.status_code}: {response.text}"
                )
            if accepted_seq == 0:
                raise RuntimeError("routine telemetry never accepted (consent not ACTIVE?)")

            repeat = await sim.post_signed(
                client, INGEST_URL, payload, sim.sign_payload(key, payload)
            )
            if repeat.status_code != 200 or repeat.json().get("reason") != "duplicate":
                raise RuntimeError(
                    f"repeat not deduplicated: {repeat.status_code} {repeat.text}"
                )

            tampered = sim.make_signed_payload(
                TENANT, PATIENT, DEVICE, accepted_seq + 1, telemetry_origin="EDGE_MQTT"
            )
            signature = sim.sign_payload(key, tampered)
            tampered["temp_c"] = 99.9
            bad = await sim.post_signed(client, INGEST_URL, tampered, signature)
            if bad.status_code != 403:
                raise RuntimeError(
                    f"tampered payload not rejected: {bad.status_code} {bad.text}"
                )

        await asyncio.sleep(2.0)
    finally:
        collector.cancel()

    if not any(message.get("seq_no") == accepted_seq for message in messages):
        raise RuntimeError("accepted telemetry was not published to MQTT")

    consent = compose(
        "exec", "-T", "postgres", "psql", "-U", "arbor", "-d", "arbor", "-tAc",
        "SELECT consent_status FROM patient_consent WHERE patient_id='p1'",
    )
    if consent.stdout.strip() != "ACTIVE":
        raise RuntimeError(f"demo consent row not ACTIVE: {consent.stdout!r}")
    print(
        "compose-main-ingest OK: routine telemetry accepted and published, "
        "repeat deduplicated, tampered payload rejected, demo consent ACTIVE"
    )


def main() -> None:
    sim = load_simulator()
    try:
        asyncio.run(run_checks(sim))
    except subprocess.CalledProcessError as exc:
        print(exc.stdout or "", file=sys.stdout)
        print(exc.stderr or "", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
