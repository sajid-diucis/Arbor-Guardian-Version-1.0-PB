"""System tests for the alert path: Stage 1, gate and cloud run together.

Simulated clock, phone network and database. Not a hardware test.
You may change the helpers if an interface changes. Do not weaken an assertion.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
for sub in ("services", "services/gateway_stage1", "services/gateway_safety_gate",
            "services/cloud_fast_track"):
    sys.path.insert(0, str(ROOT / sub))

import cloud_safety_gate as cloud  # noqa: E402
import fast_track_api as api  # noqa: E402
from crypto_signer import LocalPEMSigner  # noqa: E402
from gsm_failover import GSMFailoverService, MockGSMDriver  # noqa: E402
from local_safety_gate import LocalSafetyGate  # noqa: E402
from stage1_worker import Stage1Worker  # noqa: E402
from wal_outbox import WalOutbox  # noqa: E402

HASH = "sha256:system-test"
DHAKA = timezone(timedelta(hours=6))
NIGHT = datetime(2026, 1, 1, 22, 0, tzinfo=DHAKA)


class Home:
    """One person's Stage 1 worker with a clock the test controls."""

    def __init__(self) -> None:
        self.now = NIGHT
        self.worker = Stage1Worker(HASH)
        self.worker._now_local = lambda: self.now  # type: ignore[method-assign]

    def at(self, minutes: float, **data: Any) -> dict[str, Any] | None:
        self.now = NIGHT + timedelta(minutes=minutes)
        alert = self.worker.on_telemetry("t", "p", data)
        if alert is None:
            return None
        return self.worker.envelope(alert, tenant="t", patient="p", device_id="bed-1")

    def asleep(self) -> None:
        self.at(0, bed_present=True)
        self.at(25, bed_present=True)

    def out_of_bed(self, start: float, minutes: int) -> list[dict[str, Any]]:
        found = [self.at(start + m, bed_present=False) for m in range(minutes + 1)]
        return [item for item in found if item]


def codes(items: list[dict[str, Any]]) -> list[str]:
    return [i["code"] for i in items if not i["code"].startswith("ENV_")]


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    async def set(self, key: str, value: Any, nx: bool = False, ex: int | None = None) -> Any:
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def incr(self, key: str) -> int:
        self.data[key] = int(self.data.get(key, 0)) + 1
        return self.data[key]

    async def eval(self, _script: str, _n: int, key: str, value: str) -> int:
        if key in self.data and int(value) <= int(self.data[key]):
            return 0
        self.data[key] = value
        return 1


class SchemaPool:
    """Knows only the tables that db/init really creates."""

    def acquire(self) -> Any:
        class Conn:
            async def fetchrow(self, query: str, *_a: object) -> Any:
                if "consent_registry" in query:
                    raise RuntimeError('relation "consent_registry" does not exist')
                return {"consent_status": "ACTIVE"} if "patient_consent" in query else None

        class Ctx:
            async def __aenter__(self) -> Conn:
                return Conn()

            async def __aexit__(self, *_e: object) -> None:
                return None

        return Ctx()


class System:
    """A gate joined to a cloud dispatcher over a fake network."""

    def __init__(self, tmp: Path, *, online: bool = True, pool: Any = None) -> None:
        self.online = online
        self.lose_replies = 0
        self.replies: list[int] = []
        self.played: list[str] = []
        self.gsm = GSMFailoverService(MockGSMDriver(), "+8801000000001", "+8801000000002")
        gate_key, gate_pub = cloud.generate_p256_keypair()
        cloud_key, cloud_pub = cloud.generate_p256_keypair()
        redis = FakeRedis()
        self.dispatcher = api.FastTrackDispatcher(
            policy_hash=HASH,
            device_registry=api.DeviceRegistry({"gateway-main": gate_pub}),
            cloud_gate=cloud.CloudSafetyGate(
                policy_hash=HASH,
                signer=cloud.LocalPEMSigner(cloud_key),
                public_key_pem=cloud_pub,
                audit=cloud.WormAuditLog(tmp / "audit.jsonl"),
                consent_store=cloud.ConsentStore(redis, pool) if pool else None,
            ),
            incident_store=api.IncidentStore(),
            redis_client=redis,
        )
        self.gate = LocalSafetyGate(
            signer=LocalPEMSigner(gate_key),
            outbox=WalOutbox(tmp / "outbox.sqlite"),
            gsm=self.gsm,
            policy_hash=HASH,
            cloud_fast_track_url="http://cloud.test",
            httpx_transport=httpx.MockTransport(self._network),
            downlink_publisher=self._play,
        )

    async def _play(self, _topic: str, payload: dict[str, Any]) -> None:
        self.played.append(payload["wav_id"])

    async def _network(self, request: httpx.Request) -> httpx.Response:
        if not self.online:
            raise httpx.ConnectError("internet is down")
        result = await self.dispatcher.fast_track(
            json.loads(request.content), dict(request.headers)
        )
        self.replies.append(result.status_code)
        if self.lose_replies:
            self.lose_replies -= 1
            raise httpx.ReadTimeout("reply was lost")
        return httpx.Response(result.status_code)

    async def send(self, envelope: dict[str, Any]) -> Any:
        return await self.gate.handle_envelope("v1/t/p/safety/classified", envelope)

    @property
    def calls(self) -> list[str]:
        return self.gsm.driver.calls  # type: ignore[attr-defined]


def p1() -> dict[str, Any]:
    home = Home()
    home.asleep()
    return next(e for e in home.out_of_bed(60, 30) if e["severity"] == "P1")


# 1. Every service starts and keeps running, or fails loudly without a broker.
@pytest.mark.parametrize("folder,module", [
    ("gateway_stage1", "stage1_worker"), ("gateway_safety_gate", "local_safety_gate"),
])
def test_service_does_not_exit_silently(tmp_path: Path, folder: str, module: str) -> None:
    env = {**os.environ, "MQTT_HOST": "127.0.0.1", "MQTT_PORT": "1",
           "GATEWAY_OUTBOX_DB": str(tmp_path / "o.sqlite"),
           "PYTHONPATH": str(ROOT / "services")}
    try:
        done = subprocess.run([  # noqa: S603
                              sys.executable, "-m", module], cwd=ROOT / "services" / folder,
                              env=env, capture_output=True, timeout=8, check=False)
    except subprocess.TimeoutExpired:
        return
    assert done.returncode != 0, f"{module} exited at once and reported success"


# 2. An ordinary bathroom trip.
def test_short_trip_and_return_is_quiet() -> None:
    home = Home()
    home.asleep()
    assert codes(home.out_of_bed(60, 3)) == []
    home.at(64, bed_present=True)
    assert codes(home.out_of_bed(120, 13)) == ["P2_CHECK"], "the check must work again"


# 3. A real absence in the night still becomes P1, with one event ID.
def test_long_absence_at_night_becomes_p1() -> None:
    home = Home()
    home.asleep()
    found = [e for e in home.out_of_bed(300, 30) if e["code"].startswith("P")]
    assert found[0]["code"] == "P2_CHECK"
    assert any(e["severity"] == "P1" for e in found)
    assert len({e["event_id"] for e in found}) == 1


# 4. Getting up for the day.
def test_getting_up_in_the_morning_is_not_p1() -> None:
    home = Home()
    home.asleep()
    found = home.out_of_bed(8 * 60 + 50, 60)
    assert all(e["severity"] != "P1" for e in found)


# 5. Missing or broken bed data is unknown, not "out of bed".
@pytest.mark.parametrize("data", [
    {"status": "offline"}, {"bed_present": None}, {"bed_present": "SENSOR_FAULT"},
])
def test_unknown_bed_state_does_not_start_an_absence(data: dict[str, Any]) -> None:
    home = Home()
    home.asleep()
    home.at(60, **data)
    assert home.worker.sessions.current("t/p").state != "ABSENT"


# 6. One SOS press that is repeated is one event.
def test_repeated_sos_is_one_event() -> None:
    home = Home()
    ids = {home.at(i / 10, bed_present=True, wristband_sos=True)["event_id"]  # type: ignore[index]
           for i in range(5)}
    assert len(ids) == 1


# 7. The gateway signs, so the cloud must find the key by gateway_id.
def test_cloud_accepts_a_registered_gateway(tmp_path: Path) -> None:
    system = System(tmp_path)
    result = asyncio.run(system.send(p1()))
    assert system.replies == [202]
    assert result.cloud_acked and system.calls == []


# 8. Consent storage must work with the real tables.
def test_p1_is_dispatched_with_the_real_schema(tmp_path: Path) -> None:
    system = System(tmp_path, pool=SchemaPool())
    assert asyncio.run(system.send(p1())).cloud_acked


# 9. Internet down: call each contact once, not every 15 seconds.
def test_offline_episode_calls_each_contact_once(tmp_path: Path) -> None:
    async def run() -> System:
        system = System(tmp_path, online=False)
        alert = p1()
        for i in range(8):
            await system.send({**alert, "seq_no": alert["seq_no"] + i})
        return system

    assert len(asyncio.run(run()).calls) == 2


# 10. The cloud accepted, but its reply was lost.
def test_lost_reply_can_be_synced(tmp_path: Path) -> None:
    async def run() -> int:
        system = System(tmp_path)
        system.lose_replies = 1
        await system.send(p1())
        return await system.gate.wan_recovery_once()

    assert asyncio.run(run()) == 1


# 11. Never say "alert sent" when nothing was sent.
def test_no_false_alert_sent_message(tmp_path: Path) -> None:
    async def run() -> System:
        system = System(tmp_path, online=False)
        system.gsm.driver.send_sms = lambda *_a: False  # type: ignore[method-assign]
        system.gsm.driver.place_voice_call = lambda *_a: False  # type: ignore[method-assign]
        await system.send(p1())
        return system

    assert "alert_dispatched_bn" not in asyncio.run(run()).played
