#!/usr/bin/env python3
"""Run the Phase 1 alert-path scenarios in one process (simulated clock/network).

This is a local simulation, not a hardware test. The same scenarios are enforced
by `tests/e2e/test_phase1_system.py`. Real Docker and GSM runs remain
environment-dependent and are not claimed by this script.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_PATH = ROOT / "tests" / "e2e" / "test_phase1_system.py"


def _load_phase1_module() -> object:
    spec = importlib.util.spec_from_file_location("phase1_system", TEST_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load phase1 system module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _home_results(mod: object) -> tuple[list[tuple[str, bool]], object]:
    checks: list[tuple[str, bool]] = []

    home = mod.Home()
    home.asleep()
    short = mod.codes(home.out_of_bed(60, 3))
    home.at(64, bed_present=True)
    recheck = mod.codes(home.out_of_bed(120, 13))
    short_ok = short == [] and recheck == ["P2_CHECK"]
    checks.append(("short trip is quiet, check works again", short_ok))

    home = mod.Home()
    home.asleep()
    found = [e for e in home.out_of_bed(300, 30) if e["code"].startswith("P")]
    checks.append(
        ("out-of-bed no answer becomes P1 with one event id",
         found[0]["code"] == "P2_CHECK"
         and any(e["severity"] == "P1" for e in found)
         and len({e["event_id"] for e in found}) == 1)
    )

    home = mod.Home()
    home.asleep()
    p2_event = next(e for e in home.out_of_bed(300, 12) if e["code"] == "P2_CHECK")
    home.worker.handle_bedside_answer("t", "p", "FINE")
    after_answer = home.out_of_bed(312, 8)
    checks.append(("answered 'I am fine' does not become P1",
                   all(e["severity"] != "P1" for e in after_answer) and p2_event))

    home = mod.Home()
    home.asleep()
    morning = home.out_of_bed(8 * 60 + 50, 60)
    checks.append(("getting up at 06:50 is not P1", all(e["severity"] != "P1" for e in morning)))

    home = mod.Home()
    ids = {home.at(i / 10, bed_present=True, wristband_sos=True)["event_id"] for i in range(5)}
    checks.append(("five SOS presses are one event", len(ids) == 1))

    home = mod.Home()
    home.asleep()
    home.at(60, bed_present="SENSOR_FAULT")
    checks.append(("sensor fault is not an absence",
                   home.worker.sessions.current("t/p").state != "ABSENT"))

    home = mod.Home()
    sess = home.worker.sessions
    first = mod.NIGHT
    sess.observe("t/p", True, first)
    sess.observe("t/p", True, first + mod.timedelta(minutes=25))
    sess.observe("t/p", False, first + mod.timedelta(minutes=38))
    sess.observe("t/p", True, first + mod.timedelta(minutes=39))
    second = mod.NIGHT + mod.timedelta(hours=24)
    sess.observe("t/p", True, second)
    sess.observe("t/p", True, second + mod.timedelta(minutes=25))
    out = sess.observe("t/p", False, second + mod.timedelta(minutes=38))
    checks.append(("second night check works again", out.state == "ABSENT" and bool(out.event_id)))

    return checks, home


def _system_results(mod: object) -> list[tuple[str, bool]]:
    results: list[tuple[str, bool]] = []
    with tempfile.TemporaryDirectory() as tmp:
        async def offline_then_online() -> tuple[object, int]:
            system = mod.System(Path(tmp), online=False)
            await system.send(mod.p1())
            system.online = True
            synced = await system.gate.wan_recovery_once()
            return system, synced

        system, synced = asyncio.run(offline_then_online())
        results.append(
            (
                "internet off then on calls once and syncs",
                len(system.calls) == 2 and synced == 1,
            )
        )

        async def lost_reply() -> int:
            system = mod.System(Path(tmp) / "lost")
            system.lose_replies = 1
            await system.send(mod.p1())
            return await system.gate.wan_recovery_once()

        results.append(("lost reply is recovered", asyncio.run(lost_reply()) == 1))
    return results


def main() -> int:
    sys.path.insert(0, str(ROOT / "services"))
    sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))
    sys.path.insert(0, str(ROOT / "services" / "gateway_safety_gate"))
    sys.path.insert(0, str(ROOT / "services" / "cloud_fast_track"))
    mod = _load_phase1_module()
    failed = 0
    for name, ok in _home_results(mod)[0] + _system_results(mod):
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
        failed += 0 if ok else 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
