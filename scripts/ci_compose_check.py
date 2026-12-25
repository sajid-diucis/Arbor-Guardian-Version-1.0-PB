#!/usr/bin/env python3
"""compose-check driver for the main docker-compose.yml.

Proves, without running any explanation script by hand, that the stack:
  * accepts signed demo routine telemetry and publishes it to MQTT,
  * produces a nocturnal absence (P1) alert that the cloud dispatches,
  * auto-creates an Event Explanation for that alert via the dispatch trigger,
  * still dispatches a later alert when the Event Explanation Agent is down.

Simulated patient time is carried in each message's ``device_ts`` and honoured
by Stage 1 only when STAGE1_TEST_CLOCK_FROM_PAYLOAD=1 (set here, refused in
production). The emitted alert envelope carries real wall-clock time, so the
cloud timestamp-skew guard still applies. Not a hardware test.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiomqtt
import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "docker-compose.yml"
INGEST_URL = "http://localhost:8001/api/v1/ingest"
INGEST_HEALTH = "http://localhost:8001/health"
EXPLAIN_HEALTH = "http://localhost:8002/health"
DEVICE = "esp32s3-dhaka-bed-001"
TENANT = "t1"
PATIENT = "p1"
DHAKA = ZoneInfo("Asia/Dhaka")
POLICY_HASH = "sha256:compose-check"
SERVICES = [
    "postgres",
    "redis",
    "mosquitto",
    "ingestion",
    "gateway_stage1",
    "gateway_safety_gate",
    "cloud_fast_track",
    "care_pathway",
    "event-explanation",
    "incident-evidence-mcp",
]


def load_simulator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "hil_simulator", ROOT / "simulator" / "hil_simulator.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load simulator/hil_simulator.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compose(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError("docker not found on PATH")
    return subprocess.run(  # noqa: S603
        [docker, "compose", "-f", str(COMPOSE_FILE), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


def psql(env: dict[str, str], sql: str) -> str:
    result = compose(
        env, "exec", "-T", "postgres", "psql", "-U", "arbor", "-d", "arbor", "-tAc", sql
    )
    return result.stdout.strip()


def cloud_voice_calls(env: dict[str, str]) -> int:
    logs = compose(env, "logs", "cloud_fast_track", "--no-color").stdout
    return logs.count("MOCK_TELECOM voice_call")


async def wait_http(url: str, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(timeout=5.0) as client:
        while time.monotonic() < deadline:
            try:
                if (await client.get(url)).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(2.0)
    raise RuntimeError(f"{url} never became ready")


async def wait_for(predicate: Any, timeout_s: float, what: str) -> Any:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        await asyncio.sleep(2.0)
    raise RuntimeError(f"timed out waiting for {what}")


def sim_ts(minute: float) -> int:
    night = datetime(2026, 1, 1, 22, 0, tzinfo=DHAKA)
    return int((night + timedelta(minutes=minute)).timestamp())


class Driver:
    def __init__(self, sim: Any, env: dict[str, str], key: Any) -> None:
        self.sim = sim
        self.env = env
        self.key = key
        self.seq = 0
        self.classified: list[dict[str, Any]] = []

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def telemetry(self, minute: float, bed_present: bool) -> dict[str, Any]:
        return {
            "device_id": DEVICE,
            "tenant_id": TENANT,
            "patient_id": PATIENT,
            "telemetry_origin": "EDGE_MQTT",
            "seq_no": self.next_seq(),
            "bed_present": bed_present,
            "restlessness_idx": 0.0,
            "temp_c": 28.0,
            "humidity_pct": 60.0,
            "privacy_paused": False,
            "event_type": "wellness",
            "severity": "P4",
            "device_ts": sim_ts(minute),
        }

    async def ingest(self, client: httpx.AsyncClient, payload: dict[str, Any]) -> None:
        signature = self.sim.sign_payload(self.key, payload)
        response = await self.sim.post_signed(client, INGEST_URL, payload, signature)
        if response.status_code != 202:
            raise RuntimeError(
                f"ingest returned {response.status_code}: {response.text}"
            )

    async def collect_classified(self, ready: asyncio.Event) -> None:
        async with aiomqtt.Client(hostname="localhost", port=1883) as client:
            await client.subscribe("v1/+/+/safety/classified")
            ready.set()
            async for message in client.messages:
                payload = json.loads(message.payload)
                if isinstance(payload, dict):
                    self.classified.append({**payload, "_topic": str(message.topic)})

    def incident_for(self, event_id: str) -> str:
        return psql(
            self.env,
            "SELECT incident_id FROM safety_incidents "  # noqa: S608
            f"WHERE event_id='{event_id}' AND cloud_dispatched=true LIMIT 1",
        )

    def explanation_count(self, incident_id: str) -> int:
        query = (
            "SELECT count(*) FROM event_explanations "  # noqa: S608
            f"WHERE incident_id='{incident_id}'"
        )
        value = psql(self.env, query)
        return int(value or "0")


async def run_checks(sim: Any, env: dict[str, str], edge_key: Any) -> None:
    driver = Driver(sim, env, edge_key)
    await wait_http(INGEST_HEALTH, 240.0)
    await wait_http(EXPLAIN_HEALTH, 240.0)

    ready = asyncio.Event()
    collector = asyncio.create_task(driver.collect_classified(ready))
    await asyncio.wait_for(ready.wait(), timeout=30.0)

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            # 1. Demo routine telemetry is accepted and published.
            def routine_recorded() -> bool:
                return psql(
                    env,
                    "SELECT count(*) FROM telemetry_epochs "  # noqa: S608
                    f"WHERE patient_id='{PATIENT}'",
                ) not in {"", "0"}

            routine_deadline = time.monotonic() + 90.0
            while not routine_recorded():
                if time.monotonic() > routine_deadline:
                    raise RuntimeError("routine telemetry never recorded by care_pathway")
                await driver.ingest(client, driver.telemetry(0, True))
                await asyncio.sleep(3.0)
            print("compose-check: demo routine telemetry accepted and recorded")

            # 2. Nocturnal absence produces a P1 alert dispatched by the cloud.
            await driver.ingest(client, driver.telemetry(0, True))
            await driver.ingest(client, driver.telemetry(25, True))
            for minute in range(200, 231):
                await driver.ingest(client, driver.telemetry(minute, False))
                await asyncio.sleep(0.03)

            def absence_p1() -> str:
                for item in driver.classified:
                    if str(item.get("severity")) == "P1" and str(
                        item.get("patient_id")
                    ) == PATIENT:
                        return str(item.get("event_id"))
                return ""

            event_id = await wait_for(absence_p1, 90.0, "absence P1 on MQTT")
            incident_id = await wait_for(
                lambda: driver.incident_for(event_id), 90.0, "cloud dispatch of absence"
            )
            await wait_for(
                lambda: cloud_voice_calls(env) >= 1, 60.0, "cloud mock telecom fan-out"
            )
            print(f"compose-check: absence alert dispatched (incident {incident_id})")

            # 3. The dispatch trigger auto-created an explanation (no manual script).
            await wait_for(
                lambda: driver.explanation_count(incident_id) >= 1,
                90.0,
                "auto-created event explanation",
            )
            print("compose-check: event explanation auto-created for the absence alert")

            # 4. Agent failure must not stop the alert.
            compose(env, "stop", "event-explanation")
            before = cloud_voice_calls(env)
            # Return to bed to close the absence episode so the SOS is a new incident.
            await driver.ingest(client, driver.telemetry(300, True))
            await asyncio.sleep(0.2)
            sos = {
                "device_id": DEVICE,
                "tenant_id": TENANT,
                "patient_id": PATIENT,
                "telemetry_origin": "EDGE_MQTT",
                "seq_no": driver.next_seq(),
                "event_id": "evt-compose-check-sos",
                "event_type": "sos",
                "severity": "P1",
                "wristband_sos": True,
                "bed_present": False,
                "privacy_paused": False,
                "device_ts": sim_ts(400),
            }
            await driver.ingest(client, sos)
            # Stage 1 emits its own envelope event_id; pick the new P1 (not the
            # absence episode) from the classified stream.
            def sos_p1() -> str:
                for item in driver.classified:
                    candidate = str(item.get("event_id"))
                    if (
                        str(item.get("severity")) == "P1"
                        and candidate
                        and candidate != event_id
                    ):
                        return candidate
                return ""

            sos_event_id = await wait_for(sos_p1, 90.0, "SOS P1 on MQTT")
            sos_incident = await wait_for(
                lambda: driver.incident_for(sos_event_id),
                90.0,
                "cloud dispatch of SOS with agent down",
            )
            await wait_for(
                lambda: cloud_voice_calls(env) > before,
                60.0,
                "alert fan-out with explanation agent down",
            )
            await asyncio.sleep(5.0)
            if driver.explanation_count(sos_incident) != 0:
                raise RuntimeError("explanation created while the agent was down")
            print("compose-check: alert still dispatched with the explanation agent down")
    finally:
        collector.cancel()

    print("compose-check OK")


def main() -> None:
    sim = load_simulator()
    edge_key = sim.generate_runtime_key()
    registry_path = ROOT / "device_registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registry[DEVICE] = {
        "public_key_pem": sim.public_key_pem(edge_key),
        "patient_id": PATIENT,
        "tenant_id": TENANT,
        "telemetry_origin": "EDGE_MQTT",
    }
    registry_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")

    gate_key = ec.generate_private_key(ec.SECP256R1())
    gate_priv = gate_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    gate_pub = (
        gate_key.public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("utf-8")
    )

    env = dict(os.environ)
    env.update(
        {
            "STAGE1_TEST_CLOCK_FROM_PAYLOAD": "1",
            "SAFETY_POLICY_HASH": POLICY_HASH,
            "CLOUD_FAST_TRACK_URL": "http://cloud_fast_track:8080",
            "SAFETY_GATE_KEY_PEM": gate_priv,
            "TELECOM_MODE": "MOCK",
            "TIER1_NUMBERS": "+8801400000001",
            "TIER2_NUMBERS": "+8801400000002",
            "ESCALATION_TIMEOUT_SECONDS": "90",
        }
    )

    try:
        compose(env, "up", "-d", "--build", *SERVICES)
        ready = False
        for _ in range(90):
            probe = subprocess.run(  # noqa: S603
                [
                    shutil.which("docker") or "docker",
                    "compose",
                    "-f",
                    str(COMPOSE_FILE),
                    "exec",
                    "-T",
                    "postgres",
                    "pg_isready",
                    "-U",
                    "arbor",
                    "-d",
                    "arbor",
                ],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            if probe.returncode == 0:
                ready = True
                break
            time.sleep(2.0)
        if not ready:
            raise RuntimeError("postgres did not become ready")
        psql(
            env,
            "INSERT INTO device_registry (device_id, public_key_pem) "  # noqa: S608
            f"VALUES ('gateway-main', $gate${gate_pub}$gate$) "
            "ON CONFLICT (device_id) DO UPDATE SET public_key_pem = EXCLUDED.public_key_pem;",
        )
        asyncio.run(run_checks(sim, env, edge_key))
    except subprocess.CalledProcessError as exc:
        print(exc.stdout or "", file=sys.stdout)
        print(exc.stderr or "", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
