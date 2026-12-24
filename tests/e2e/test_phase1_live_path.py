"""Live-path tests: messages go through Stage1Worker.run(), as in the real service.

Simulated clock, MQTT and phone network. Not a hardware test.
You may change the helpers if an interface changes. Do not weaken an assertion.
"""
from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parents[1] / "services", HERE.parents[1] / "services/gateway_stage1"):
    sys.path.insert(0, str(folder))

import stage1_worker  # noqa: E402
from test_phase1_system import NIGHT, Home, System, p1  # noqa: E402

BED = "telemetry/canonical"
ACUTE = "events/acute"
ANSWER = "safety/p2_check_answer"
MORNING = 8 * 60 + 50  # 06:50
Message = tuple[float, str, dict[str, Any]]


def run_live(monkeypatch: pytest.MonkeyPatch, script: list[Message]) -> list[dict[str, Any]]:
    """Feed messages to the real run() loop and return the alerts that it publishes."""
    home = Home()
    sent: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, **_kw: object) -> None:
            self.messages = self._feed()

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *_e: object) -> None:
            return None

        async def subscribe(self, _topic: str, **_kw: object) -> None:
            return None

        async def publish(self, topic: str, payload: Any = None, **_kw: object) -> None:
            if topic.endswith("safety/classified"):
                minute = (home.now - NIGHT).total_seconds() / 60
                sent.append({**json.loads(payload), "minute": minute})

        async def _feed(self) -> AsyncIterator[Any]:
            for minute, suffix, data in script:
                home.now = NIGHT + timedelta(minutes=minute)
                yield SimpleNamespace(topic=f"v1/t/p/{suffix}", payload=json.dumps(data).encode())

    monkeypatch.setattr(stage1_worker.aiomqtt, "Client", FakeClient)
    asyncio.run(home.worker.run())
    return [e for e in sent if not str(e.get("code", "")).startswith("ENV_")]


def asleep() -> list[Message]:
    return [(0, BED, {"bed_present": True}), (25, BED, {"bed_present": True})]


def away(start: float, minutes: int) -> list[Message]:
    return [(start + m, BED, {"bed_present": False}) for m in range(minutes + 1)]


def severities(items: list[dict[str, Any]]) -> list[str]:
    return [str(i.get("severity")) for i in items]


# 1. Control: a long absence at night is still a P1.
def test_live_long_absence_is_p1(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "P1" in severities(run_live(monkeypatch, asleep() + away(300, 30)))


# 2. The morning rule must work in the running service.
def test_live_morning_rise_is_quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    found = run_live(monkeypatch, asleep() + away(MORNING, 60))
    assert "P1" not in severities(found)
    assert [e["code"] for e in found].count("MORNING_UP_QUIET") == 1


# 3. A real emergency in the morning is still a P1, before and after the quiet message.
@pytest.mark.parametrize("after", [3, 40])
@pytest.mark.parametrize("signal", [
    {"wristband_sos": True},
    {"bangla_help_kws": True},
    {"acoustic_impact": True, "post_impact_stillness_s": 15},
])
def test_live_morning_emergency_is_p1(
    monkeypatch: pytest.MonkeyPatch, after: int, signal: dict[str, Any]
) -> None:
    script = asleep() + away(MORNING, after)
    script.append((MORNING + after + 0.5, ACUTE, {"bed_present": False, **signal}))
    assert "P1" in severities(run_live(monkeypatch, script))


# 3b. The same rule in the function that the other tests call.
def test_morning_sos_is_p1_in_on_telemetry() -> None:
    home = Home()
    home.asleep()
    home.at(MORNING, bed_present=False)
    alert = home.at(MORNING + 5, bed_present=False, wristband_sos=True)
    assert alert is not None and alert["severity"] == "P1"


# 4. The quiet message must reach the family, without a phone call.
def test_quiet_message_reaches_the_family(tmp_path: Path) -> None:
    home = Home()
    home.asleep()
    quiet = next(e for e in home.out_of_bed(MORNING, 60) if e["code"] == "MORNING_UP_QUIET")
    system = System(tmp_path, online=False)
    asyncio.run(system.send(quiet))
    assert system.gsm.driver.sent_sms  # type: ignore[attr-defined]
    assert system.calls == []


# 5. The answer to the check.
def test_live_answer_help_is_p1_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    script = asleep() + away(300, 13) + [(313.5, ANSWER, {"response_intent": "HELP"})]
    assert "P1" in severities(run_live(monkeypatch, script))


def test_live_answer_fine_stops_the_p1(monkeypatch: pytest.MonkeyPatch) -> None:
    script = asleep() + away(300, 13) + [(313.5, ANSWER, {"response_intent": "FINE"})]
    assert "P1" not in severities(run_live(monkeypatch, script + away(314, 8)))


# 6. A failed GSM attempt is tried again.
def test_failed_gsm_is_retried(tmp_path: Path) -> None:
    async def run() -> int:
        system = System(tmp_path, online=False)
        driver: Any = system.gsm.driver
        good = driver.send_sms, driver.place_voice_call
        driver.send_sms = driver.place_voice_call = lambda *_a: False
        alert = p1()
        await system.send(alert)
        driver.send_sms, driver.place_voice_call = good
        for i in range(1, 9):
            await system.send({**alert, "seq_no": alert["seq_no"] + i})
        return len(system.calls)

    assert asyncio.run(run()) == 2


# 7. "I am fine" pauses the alarm. It does not end the watch for the whole absence.
def test_live_fine_is_checked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    script = asleep() + away(300, 13) + [(313.5, ANSWER, {"response_intent": "FINE"})]
    found = [e for e in run_live(monkeypatch, script + away(314, 45)) if e["minute"] > 313.5]
    checks = [e["minute"] for e in found if e["code"] == "P2_CHECK"]
    alarms = [e["minute"] for e in found if e["severity"] == "P1"]
    assert len(checks) == 1 and 333 <= checks[0] <= 335
    assert alarms and 343 <= alarms[0] <= 346


# 8. "Yes, I am up" in the morning ends the watch.
def test_live_morning_yes_ends_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    script = asleep() + away(MORNING, 13)
    script.append((MORNING + 13.5, ANSWER, {"response_intent": "FINE"}))
    found = run_live(monkeypatch, script + away(MORNING + 14, 90))
    assert [e["code"] for e in found] == ["P2_CHECK"]
