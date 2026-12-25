from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

STAGE1 = Path(__file__).resolve().parents[1] / "services" / "gateway_stage1"
sys.path.insert(0, str(STAGE1))

from bathroom_time import LearnedBathroomTime  # noqa: E402
from stage1_worker import Stage1Worker  # noqa: E402

DHAKA = ZoneInfo("Asia/Dhaka")
NIGHT = datetime(2026, 1, 1, 22, 0, tzinfo=DHAKA)


def test_default_under_14_trips() -> None:
    store = LearnedBathroomTime(":memory:")
    for _ in range(13):
        store.record_trip("t/p", 20.0)
    assert store.learned_minutes("t/p") == 15.0


def test_learned_value_from_14_trips() -> None:
    store = LearnedBathroomTime(":memory:")
    for _ in range(14):
        store.record_trip("t/p", 20.0)
    assert store.learned_minutes("t/p") == pytest.approx(20.0)


def test_learned_value_lower_clamp() -> None:
    store = LearnedBathroomTime(":memory:")
    for _ in range(14):
        store.record_trip("t/p", 2.0)
    assert store.learned_minutes("t/p") == 8.0


def test_learned_value_upper_clamp() -> None:
    store = LearnedBathroomTime(":memory:")
    for _ in range(14):
        store.record_trip("t/p", 60.0)
    assert store.learned_minutes("t/p") == 30.0


def test_window_keeps_only_last_28_trips() -> None:
    store = LearnedBathroomTime(":memory:")
    for _ in range(28):
        store.record_trip("t/p", 20.0)
    for _ in range(28):
        store.record_trip("t/p", 12.0)
    assert store.learned_minutes("t/p") == pytest.approx(12.0)


def test_value_survives_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "bath.sqlite3"
    first = LearnedBathroomTime(db_path)
    for _ in range(14):
        first.record_trip("t/p", 24.0)
    first.close()
    second = LearnedBathroomTime(db_path)
    assert second.learned_minutes("t/p") == pytest.approx(24.0)


def make_worker(tmp_path: Path, name: str = "bath.sqlite3") -> Stage1Worker:
    return Stage1Worker("sha256:test", bathroom_db_path=str(tmp_path / name))


def acute_or_check(alert: Any) -> Any:
    if alert is not None and alert.severity in {"P1", "P2"}:
        return alert
    return None


def seed_trips(worker: Stage1Worker, count: int, minutes: float) -> None:
    for index in range(count):
        exit_at = NIGHT + timedelta(days=index // 6, hours=1 + index % 6)
        night_trip(worker, exit_at, minutes)


def night_trip(
    worker: Stage1Worker, exit_at: datetime, absent_min: float
) -> None:
    worker._classify("t", "p", {"bed_present": True}, exit_at - timedelta(minutes=30))
    worker._classify("t", "p", {"bed_present": True}, exit_at - timedelta(minutes=5))
    worker._classify("t", "p", {"bed_present": False}, exit_at)
    worker._classify(
        "t", "p", {"bed_present": True}, exit_at + timedelta(minutes=absent_min)
    )


def absence_alert(
    worker: Stage1Worker, exit_at: datetime, dt_min: float, **data: Any
) -> Any:
    begin_absence(worker, exit_at)
    return at_dt(worker, exit_at, dt_min, **data)


def begin_absence(worker: Stage1Worker, exit_at: datetime) -> None:
    worker._classify("t", "p", {"bed_present": True}, exit_at - timedelta(minutes=30))
    worker._classify("t", "p", {"bed_present": True}, exit_at - timedelta(minutes=5))
    worker._classify("t", "p", {"bed_present": False}, exit_at)


def at_dt(
    worker: Stage1Worker, exit_at: datetime, dt_min: float, **data: Any
) -> Any:
    return worker._classify(
        "t", "p", {"bed_present": False, **data}, exit_at + timedelta(minutes=dt_min)
    )


def test_worker_default_timing_unchanged(tmp_path: Path) -> None:
    worker = make_worker(tmp_path)
    exit_at = NIGHT + timedelta(hours=1)
    begin_absence(worker, exit_at)
    assert acute_or_check(at_dt(worker, exit_at, 10.0)) is None
    alert = acute_or_check(at_dt(worker, exit_at, 12.0))
    assert alert is not None and alert.code == "P2_CHECK"
    state, _ = worker._parse_state("t", "p", {"bed_present": False}, exit_at)
    assert state.t_i95_min == 15.0


def test_worker_uses_learned_value_and_rules_unchanged(tmp_path: Path) -> None:
    worker = make_worker(tmp_path)
    seed_trips(worker, 14, 24.0)
    exit_at = NIGHT + timedelta(days=3, hours=1)
    state, _ = worker._parse_state("t", "p", {"bed_present": False}, exit_at)
    assert state.t_i95_min == pytest.approx(24.0)

    begin_absence(worker, exit_at)
    assert acute_or_check(at_dt(worker, exit_at, 15.0)) is None
    alert = acute_or_check(at_dt(worker, exit_at, 19.0))
    assert alert is not None and alert.code == "P2_CHECK"
    assert acute_or_check(at_dt(worker, exit_at, 25.0)) is None
    escalated = acute_or_check(at_dt(worker, exit_at, 30.0))
    assert escalated is not None and escalated.severity == "P1"

    explicit, _ = worker._parse_state(
        "t", "p", {"bed_present": False, "t_i95_min": 10.0}, exit_at
    )
    assert explicit.t_i95_min == 10.0


def test_worker_learned_value_survives_restart(tmp_path: Path) -> None:
    first = make_worker(tmp_path)
    seed_trips(first, 14, 24.0)
    second = make_worker(tmp_path)
    state, _ = second._parse_state("t", "p", {"bed_present": False}, NIGHT)
    assert state.t_i95_min == pytest.approx(24.0)


def test_sos_help_impact_still_immediate_p1(tmp_path: Path) -> None:
    worker = make_worker(tmp_path)
    seed_trips(worker, 14, 60.0)
    exit_at = NIGHT + timedelta(days=3, hours=1)
    for index, data in enumerate(
        [
            {"wristband_sos": True},
            {"bangla_help_kws": True},
            {"acoustic_impact": True, "post_impact_stillness_s": 10.0},
        ]
    ):
        alert = absence_alert(worker, exit_at + timedelta(hours=index), 0.0, **data)
        assert alert is not None and alert.severity == "P1"
    state, _ = worker._parse_state("t", "p", {"bed_present": False}, exit_at)
    assert state.t_i95_min == 30.0


def test_p1_trip_not_learned(tmp_path: Path) -> None:
    worker = make_worker(tmp_path)
    exit_at = NIGHT + timedelta(hours=1)
    begin_absence(worker, exit_at)
    assert acute_or_check(at_dt(worker, exit_at, 12.0)) is not None
    escalated = acute_or_check(at_dt(worker, exit_at, 21.0))
    assert escalated is not None and escalated.severity == "P1"
    worker._classify("t", "p", {"bed_present": True}, exit_at + timedelta(minutes=21))
    state, _ = worker._parse_state("t", "p", {"bed_present": False}, exit_at)
    assert state.t_i95_min == 15.0


def test_p1_trip_answered_fine_is_learned(tmp_path: Path) -> None:
    worker = make_worker(tmp_path)
    seed_trips(worker, 13, 21.0)
    exit_at = NIGHT + timedelta(days=3, hours=1)
    begin_absence(worker, exit_at)
    assert acute_or_check(at_dt(worker, exit_at, 12.0)) is not None
    escalated = acute_or_check(at_dt(worker, exit_at, 21.0))
    assert escalated is not None and escalated.severity == "P1"
    assert worker.handle_bedside_answer("t", "p", "FINE") == "P2_CHECK_RESOLVED"
    worker._classify("t", "p", {"bed_present": True}, exit_at + timedelta(minutes=21))
    state, _ = worker._parse_state("t", "p", {"bed_present": False}, exit_at)
    assert state.t_i95_min == pytest.approx(21.0)


def test_morning_departure_not_learned(tmp_path: Path) -> None:
    worker = make_worker(tmp_path)
    morning_exit = NIGHT + timedelta(hours=8, minutes=30)
    night_trip(worker, morning_exit, 20.0)
    state, _ = worker._parse_state("t", "p", {"bed_present": False}, NIGHT)
    assert state.t_i95_min == 15.0


def test_clean_night_trips_are_learned(tmp_path: Path) -> None:
    worker = make_worker(tmp_path)
    seed_trips(worker, 14, 20.0)
    state, _ = worker._parse_state("t", "p", {"bed_present": False}, NIGHT)
    assert state.t_i95_min == pytest.approx(20.0)
