from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

STAGE1 = Path(__file__).resolve().parents[1] / "services" / "gateway_stage1"
sys.path.insert(0, str(STAGE1))

from bayesian_model import HierarchicalBayesianModel, NightlyCUSUM  # noqa: E402
from policy_engine import GatewayState, PolicyEngine  # noqa: E402
from stage1_worker import Stage1Worker  # noqa: E402


def base_covariates() -> dict:
    return {"hour": 0.0, "temp_c": 0.0, "noise_db": 0.0, "med_change": False}


def test_masked_ar1_prevents_multi_hour_masking() -> None:
    model = HierarchicalBayesianModel(
        cohort_prior_mean=np.zeros(6),
        cohort_prior_cov=np.eye(6) * 100.0,
        phi=0.9,
        residual_sigma=1.0,
    )
    model.predict(10.0, base_covariates())
    masked = model.predict(0.0, base_covariates(), prev_flagged=True)
    assert masked.mu_hat == pytest.approx(0.0, abs=1e-9)

    unmasked_model = HierarchicalBayesianModel(
        cohort_prior_mean=np.zeros(6),
        cohort_prior_cov=np.eye(6) * 100.0,
        phi=0.9,
        residual_sigma=1.0,
    )
    unmasked_model.predict(10.0, base_covariates())
    unmasked = unmasked_model.predict(0.0, base_covariates(), prev_flagged=False)
    assert unmasked.mu_hat == pytest.approx(0.9 * 10.0, abs=1e-6)


def test_nightly_cusum_fires_p4_at_threshold() -> None:
    cusum = NightlyCUSUM()
    for _ in range(7):
        cusum.update(1.0)
    assert not cusum.triggered()
    cusum.update(1.0)
    assert cusum.triggered()
    assert cusum.value == pytest.approx(4.0)


def test_t_i95_triggers_p2_check_then_p1_escalation() -> None:
    engine = PolicyEngine(policy_hash="sha256:test")
    first = GatewayState(
        device_id="d1", bed_present=False, acoustic_event="none", dt_min=12.0, t_i95_min=15.0
    )
    alert = engine.classify(first)
    assert alert is not None
    assert alert.code == "P2_CHECK"
    second = GatewayState(
        device_id="d1",
        bed_present=False,
        acoustic_event="none",
        dt_min=21.0,
        t_i95_min=15.0,
        p2_check_answered=False,
    )
    escalated = engine.classify(second)
    assert escalated is not None
    assert escalated.severity == "P1"


def test_dhaka_heat_tiers_suppress_calls_and_rate_limit_high() -> None:
    engine = PolicyEngine(policy_hash="sha256:test")
    winter = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    mild_warm = engine.classify(
        GatewayState(device_id="d1", temp_c=31.0, humidity_pct=75.0), now=winter
    )
    assert mild_warm is not None
    assert not mild_warm.voice

    digest = engine.classify(
        GatewayState(
            device_id="d2", temp_c=31.0, humidity_pct=40.0, seven_day_norm_c=30.0
        ),
        now=winter,
    )
    assert digest is not None
    assert digest.code == "ENV_HEAT_DIGEST"
    assert not digest.voice and not digest.sms

    second_digest = engine.classify(
        GatewayState(
            device_id="d2", temp_c=31.0, humidity_pct=40.0, seven_day_norm_c=30.0
        ),
        now=winter.replace(minute=5),
    )
    assert second_digest is None

    high_first = engine.classify(
        GatewayState(device_id="d3", temp_c=33.0, humidity_pct=75.0), now=winter
    )
    assert high_first is not None
    assert high_first.code == "ENV_HEAT_ADVISORY_HIGH"

    high_second = engine.classify(
        GatewayState(device_id="d3", temp_c=33.0, humidity_pct=75.0),
        now=winter.replace(hour=13),
    )
    assert high_second is None


def test_180s_missed_heartbeat_triggers_hub_offline() -> None:
    worker = Stage1Worker("sha256:test", hb_interval_s=60.0, missed_limit=3)
    worker.record_heartbeat("hub1", mini_ups_on=True, now=0.0)
    assert worker.check_deadman(179.999) == []
    advisories = worker.check_deadman(180.0)
    assert advisories[0]["code"] == "HUB_OFFLINE_ADVISORY"
    assert advisories[0]["cause"] == "MAINS_POWER_OUTAGE"

    worker_wan = Stage1Worker("sha256:test", hb_interval_s=60.0, missed_limit=3)
    worker_wan.record_heartbeat("hub2", mini_ups_on=False, now=0.0)
    assert worker_wan.check_deadman(180.0)[0]["cause"] == "WAN_OUTAGE"


def test_p1_overrides_p3_p4_simultaneously() -> None:
    engine = PolicyEngine(policy_hash="sha256:test")
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    state = GatewayState(
        device_id="d1",
        wristband_sos=True,
        temp_c=34.0,
        cusum_p4_trigger=True,
    )
    alert = engine.classify(state, now=now)
    assert alert is not None
    assert alert.severity == "P1"


def test_emg_never_classified_outside_attended_daytime() -> None:
    engine = PolicyEngine(policy_hash="sha256:test")
    nocturnal = GatewayState(
        device_id="d1",
        bed_present=True,
        session_mode="NOCTURNAL",
        emg_contact_ok=True,
        emg_distress_prob=0.9,
        emg_distress_duration_s=6.0,
    )
    alert = engine.classify(nocturnal)
    assert alert is None or alert.severity != "P2"

    attended = GatewayState(
        device_id="d2",
        bed_present=False,
        session_mode="ATTENDED_DAYTIME",
        emg_contact_ok=True,
        emg_distress_prob=0.9,
        emg_distress_duration_s=6.0,
    )
    attended_alert = engine.classify(attended)
    assert attended_alert is not None
    assert attended_alert.severity == "P2"


DHAKA = ZoneInfo("Asia/Dhaka")
NIGHT = datetime(2026, 1, 1, 22, 0, tzinfo=DHAKA)


def _leave_bed(worker: Stage1Worker, device: str, exit_at: datetime) -> None:
    worker._classify(
        "t", "p", {"device_id": device, "seq_no": 1, "bed_present": True},
        exit_at - timedelta(minutes=30),
    )
    worker._classify(
        "t", "p", {"device_id": device, "seq_no": 2, "bed_present": True},
        exit_at - timedelta(minutes=5),
    )
    worker._classify(
        "t", "p", {"device_id": device, "seq_no": 3, "bed_present": False}, exit_at
    )


def test_stale_in_bed_does_not_move_p2_or_p1() -> None:
    worker = Stage1Worker("sha256:test")
    device = "bed-001"
    exit_at = NIGHT + timedelta(hours=1)
    _leave_bed(worker, device, exit_at)
    session = worker.sessions.current("t/p")
    assert session.state == "ABSENT"
    event_id = session.event_id
    bed_exit_at = session.bed_exit_at

    # An old "in bed" (seq 2 < last accepted 3) arrives 10 minutes after leaving.
    stale = worker._classify(
        "t", "p", {"device_id": device, "seq_no": 2, "bed_present": True},
        exit_at + timedelta(minutes=10),
    )
    assert stale is None
    session = worker.sessions.current("t/p")
    assert session.state == "ABSENT"
    assert session.event_id == event_id
    assert session.bed_exit_at == bed_exit_at

    # P2 and P1 still fire on the original absence schedule.
    p2 = worker._classify(
        "t", "p", {"device_id": device, "seq_no": 4, "bed_present": False},
        exit_at + timedelta(minutes=12),
    )
    assert p2 is not None and p2.code == "P2_CHECK"
    p1 = worker._classify(
        "t", "p", {"device_id": device, "seq_no": 5, "bed_present": False},
        exit_at + timedelta(minutes=21),
    )
    assert p1 is not None and p1.severity == "P1"


def test_acute_bypasses_seq_guard() -> None:
    worker = Stage1Worker("sha256:test")
    device = "bed-002"
    exit_at = NIGHT + timedelta(hours=1)
    _leave_bed(worker, device, exit_at)

    acute = worker._classify(
        "t", "p",
        {
            "device_id": device,
            "seq_no": 1,
            "event_id": "evt-sos",
            "event_type": "sos",
            "bed_present": False,
            "wristband_sos": True,
        },
        exit_at + timedelta(minutes=1),
    )
    assert acute is not None and acute.severity == "P1"
