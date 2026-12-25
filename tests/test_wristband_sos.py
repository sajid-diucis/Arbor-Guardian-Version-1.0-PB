"""Wristband SOS contract, host build, and gateway BLE intake tests.

The firmware logic is compiled with plain gcc/g++ on the host; no board,
Zephyr SDK, radio, or patient data is involved.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
STAGE1 = ROOT / "services" / "gateway_stage1"
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(STAGE1))

from ble_sos import BleSosFrame, BleSosReceiver  # noqa: E402
from stage1_worker import Stage1Worker  # noqa: E402

WRISTBAND = ROOT / "firmware" / "nrf52840_wristband"
MAIN_C = WRISTBAND / "src" / "main.c"
STUBS = ROOT / "firmware" / "tests" / "zephyr_stubs"


def function_body(source: str, signature: str) -> str:
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for pos in range(brace, len(source)):
        if source[pos] == "{":
            depth += 1
        elif source[pos] == "}":
            depth -= 1
            if depth == 0:
                return source[brace : pos + 1]
    raise AssertionError(f"unbalanced braces after {signature}")


def test_isr_records_edges_only() -> None:
    source = MAIN_C.read_text(encoding="utf-8")
    isr = function_body(source, "static void sw1_isr(")
    for forbidden in ("k_msleep", "k_sleep", "k_busy_wait", "sos_tick", "bt_gatt_notify"):
        assert forbidden not in isr, f"ISR must not call {forbidden}"
    assert "sos_press_edge" in isr and "sos_release_edge" in isr
    assert "GPIO_INT_EDGE_BOTH" in source


def test_long_press_and_repeat_run_in_main_loop() -> None:
    source = MAIN_C.read_text(encoding="utf-8")
    loop = function_body(source, "void main(")
    assert "sos_tick" in loop, "long-press detection must run in the main loop"
    assert "bt_gatt_notify" in loop, "SOS must be sent over BLE"
    assert "encode_counter(sos.counter)" in loop
    ack = function_body(source, "static ssize_t ack_write(")
    assert "sos_on_ack" in ack, "gateway ACK write must confirm the counter"


@pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc not available")
def test_host_build_of_main_c(tmp_path: Path) -> None:
    result = subprocess.run(  # noqa: S603
        [
            shutil.which("gcc") or "gcc",
            "-std=c11",
            "-ffreestanding",
            "-fno-builtin",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(STUBS),
            "-I",
            str(WRISTBAND / "include"),
            "-c",
            str(MAIN_C),
            "-o",
            str(tmp_path / "wristband_main.o"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not available")
def test_host_sos_state_machine(tmp_path: Path) -> None:
    binary = tmp_path / "test_wristband_sos"
    build = subprocess.run(  # noqa: S603
        [
            shutil.which("g++") or "g++",
            "-std=c++17",
            "-O2",
            "-Wall",
            "-Werror",
            str(ROOT / "firmware" / "tests" / "test_wristband_sos.cpp"),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert build.returncode == 0, build.stderr
    run = subprocess.run([str(binary)], capture_output=True, text=True, check=False)  # noqa: S603
    assert run.returncode == 0, run.stdout + run.stderr
    assert "ALL WRISTBAND SOS TESTS PASSED" in run.stdout


def make_receiver() -> tuple[BleSosReceiver, Stage1Worker]:
    worker = Stage1Worker(bathroom_db_path=":memory:")
    return BleSosReceiver(worker), worker


def test_first_sos_frame_becomes_p1_with_ack() -> None:
    receiver, worker = make_receiver()
    outcome = receiver.handle_sos("t1", "p1", "wristband-001", 1)
    assert outcome.duplicate is False
    assert outcome.ack == {"device_id": "wristband-001", "counter": 1}
    assert outcome.alert is not None
    assert outcome.alert.severity == "P1"
    assert outcome.alert.code == "P1_ESCALATION"
    envelope = worker.envelope(
        outcome.alert, tenant="t1", patient="p1", device_id=outcome.device_id
    )
    assert envelope["severity"] == "P1"
    assert envelope["device_id"] == "wristband-001"


def test_repeat_frames_are_acked_but_not_re_escalated() -> None:
    receiver, _ = make_receiver()
    first = receiver.handle_sos("t1", "p1", "wristband-001", 7)
    assert first.alert is not None
    for _ in range(5):
        repeat = receiver.handle_sos("t1", "p1", "wristband-001", 7)
        assert repeat.duplicate is True
        assert repeat.alert is None
        assert repeat.ack == {"device_id": "wristband-001", "counter": 7}


def test_new_counter_is_a_new_p1_episode() -> None:
    receiver, _ = make_receiver()
    receiver.handle_sos("t1", "p1", "wristband-001", 1)
    second = receiver.handle_sos("t1", "p1", "wristband-001", 2)
    assert second.duplicate is False
    assert second.alert is not None and second.alert.severity == "P1"


def test_sos_while_in_bed_is_still_p1() -> None:
    receiver, worker = make_receiver()
    worker.on_telemetry("t1", "p1", {"bed_present": True})
    outcome = receiver.handle_sos("t1", "p1", "wristband-001", 1)
    assert outcome.alert is not None and outcome.alert.severity == "P1"


def test_sos_never_suppressed_even_if_policy_returns_none() -> None:
    receiver, worker = make_receiver()
    worker.on_telemetry = lambda *args, **kwargs: None  # type: ignore[method-assign]
    outcome = receiver.handle_sos("t1", "p1", "wristband-001", 3)
    assert outcome.alert is not None
    assert outcome.alert.severity == "P1"
    assert outcome.alert.voice and outcome.alert.sms


def test_devices_are_deduped_independently() -> None:
    receiver, _ = make_receiver()
    a = receiver.handle_sos("t1", "p1", "wristband-001", 1)
    b = receiver.handle_sos("t1", "p2", "wristband-002", 1)
    assert a.alert is not None and b.alert is not None
    assert receiver.handle_sos("t1", "p1", "wristband-001", 1).duplicate is True
    assert receiver.handle_sos("t1", "p2", "wristband-002", 1).duplicate is True


def test_frame_validation() -> None:
    frame = BleSosFrame.model_validate_json('{"device_id": "wristband-001", "counter": 4}')
    assert frame.counter == 4
    with pytest.raises(ValidationError):
        BleSosFrame.model_validate_json('{"device_id": "", "counter": 1}')
    with pytest.raises(ValidationError):
        BleSosFrame.model_validate_json('{"device_id": "w", "counter": -1}')
    with pytest.raises(ValidationError):
        BleSosFrame.model_validate_json('{"device_id": "w", "counter": 4294967296}')
    with pytest.raises(ValidationError):
        BleSosFrame.model_validate_json("not json")
