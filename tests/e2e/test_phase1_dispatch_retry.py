"""The gate must finish a failed GSM dispatch by itself, without a new alert.

Simulated phone network. Not a hardware test. Do not weaken an assertion.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_phase1_system import System, p1  # noqa: E402


async def _one_alert(tmp: Path, *, sms_works: bool) -> tuple[System, Any, Any]:
    """Send one P1 while calls fail, then repair the phone network."""
    system = System(tmp, online=False)
    driver: Any = system.gsm.driver
    good_sms, good_call = driver.send_sms, driver.place_voice_call
    driver.place_voice_call = lambda *_a: False
    if not sms_works:
        driver.send_sms = lambda *_a: False
    result = await system.send(p1())
    driver.send_sms, driver.place_voice_call = good_sms, good_call
    return system, driver, result


# 1. An SOS or a second-check P1 arrives only once. Nothing else will start a retry.
def test_gate_retries_without_a_new_alert(tmp_path: Path) -> None:
    async def run() -> tuple[int, int]:
        system, driver, _ = await _one_alert(tmp_path, sms_works=False)
        for _i in range(4):
            await system.gate.retry_pending_dispatch()
        return len(system.calls), len(driver.sent_sms)

    assert asyncio.run(run()) == (2, 2)


# 2. An SMS does not wake a sleeping person, so a failed call is tried again alone.
def test_failed_call_is_retried_when_sms_worked(tmp_path: Path) -> None:
    async def run() -> tuple[int, int]:
        system, driver, _ = await _one_alert(tmp_path, sms_works=True)
        for _i in range(4):
            await system.gate.retry_pending_dispatch()
        return len(system.calls), len(driver.sent_sms)

    assert asyncio.run(run()) == (2, 2)


# 3. The family may be a father, a grandmother or anyone else.
def test_quiet_sms_names_no_relation() -> None:
    from gsm_failover import BANGLA_QUIET_SMS

    assert "মা " not in BANGLA_QUIET_SMS and "বাবা" not in BANGLA_QUIET_SMS
