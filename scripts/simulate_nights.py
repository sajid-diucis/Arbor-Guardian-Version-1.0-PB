#!/usr/bin/env python3
"""Simulated comparison: fixed absence timers vs Arbor (internet-only and full).

SIMULATED ONLY. This is not a clinical trial and not a hardware test. All
assumptions below were fixed before the first run and were not tuned afterwards.
The alert decisions come from the running decision functions in
services/gateway_stage1 (PolicyEngine.classify and LearnedBathroomTime); only the
night generation and the contact/transport layer are simulated.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))

from bathroom_time import LearnedBathroomTime  # noqa: E402
from policy_engine import GatewayState, PolicyEngine  # noqa: E402

SEED = 20261225
PEOPLE = 1000
NORMAL_NIGHTS = 30
EMERGENCY_NIGHTS = 1000
POLICY_HASH = "sha256:simulated-comparison"

ASSUMPTIONS: dict[str, Any] = {
    "label": "simulated",
    "seed": SEED,
    "people": PEOPLE,
    "normal_nights_per_person": NORMAL_NIGHTS,
    "emergency_nights": EMERGENCY_NIGHTS,
    "night_window": "21:00-07:00 (600 min), 1-minute telemetry epochs",
    "bathroom_trips_per_night": "Poisson(mean=1.0)",
    "trip_duration_min": "lognormal(median=6.0, sigma=0.5), capped at 120 min",
    "p2_check_answer": "answered with p=0.90 exactly 1 minute after the voice check",
    "learning": "LearnedBathroomTime over the last 28 trips (>=14 trips, clamped 8-30 min)",
    "escalation": "PolicyEngine P1 when dt > max(T_i95+5, 18) min and check unanswered",
    "emergency_mix": {"wristband_sos": 0.2, "fall_impact_stillness": 0.3, "incapacitation": 0.5},
    "emergency_setting": "all emergencies happen out of bed during a bathroom absence",
    "emergency_learning": (
        "T_i95 trained on 30 simulated normal nights per person before the emergency night"
    ),
    "internet_up_probability": 0.90,
    "internet_contact_success": 0.97,
    "internet_contact_delay_min": "lognormal(median=1.0, sigma=0.6)",
    "gsm_contact_success": 0.90,
    "gsm_contact_delay_min": "lognormal(median=3.0, sigma=0.5), from alert time",
    "fixed_timer_arm": (
        "absence-only timer; no sensors, no voice check; same internet contact model"
    ),
    "arbor_internet_only": "learned window + P2 voice check + escalation; no GSM fallback",
    "arbor_full": "internet-only plus GSM failover when the internet path fails",
    "not_tuned": "parameters fixed before the first run; no post-hoc adjustment",
}

FIXED_TIMERS = (10, 18, 30)


def draw_trip_duration(rng: np.random.Generator) -> float:
    return float(min(120.0, rng.lognormal(math.log(6.0), 0.5)))


def simulate_normal_nights(rng: np.random.Generator) -> dict[str, np.ndarray]:
    """Return per-person false-P1 counts for each arm over 30 normal nights."""
    arms = [f"timer_{timer}" for timer in FIXED_TIMERS] + ["arbor_internet_only", "arbor_full"]
    counts: dict[str, np.ndarray] = {arm: np.zeros(PEOPLE) for arm in arms}
    for person in range(PEOPLE):
        device = f"sim-person-{person}"
        learner = LearnedBathroomTime(":memory:")
        engine = PolicyEngine(POLICY_HASH)
        for _night in range(NORMAL_NIGHTS):
            trips = int(rng.poisson(1.0))
            for _trip in range(trips):
                duration = draw_trip_duration(rng)
                answered = bool(rng.random() < 0.90)
                for timer in FIXED_TIMERS:
                    if duration > timer:
                        counts[f"timer_{timer}"][person] += 1
                t_i95 = learner.learned_minutes(device)
                state = GatewayState(
                    device_id=device,
                    bed_present=False,
                    session_mode="NOCTURNAL",
                    t_i95_min=t_i95,
                )
                answer_at = -1.0
                fired = False
                for minute in range(1, int(math.ceil(duration)) + 1):
                    state.dt_min = float(minute)
                    if answered and answer_at >= 0 and minute >= answer_at:
                        state.p2_check_answered = True
                    alert = engine.classify(state)
                    if alert is None:
                        continue
                    if alert.code == "P2_CHECK" and answer_at < 0:
                        answer_at = float(minute + 1)
                    if alert.severity == "P1":
                        fired = True
                        break
                if fired:
                    counts["arbor_internet_only"][person] += 1
                    counts["arbor_full"][person] += 1
                learner.record_trip(device, duration)
                engine.reset_episode(device)
        learner.close()
    return counts


def arbor_detection_minute(kind: str, t_i95: float, device: str) -> float:
    engine = PolicyEngine(POLICY_HASH)
    state = GatewayState(
        device_id=device,
        bed_present=False,
        session_mode="NOCTURNAL",
        t_i95_min=t_i95,
    )
    if kind == "wristband_sos":
        state.wristband_sos = True
    elif kind == "fall_impact_stillness":
        state.acoustic_impact = True
        state.post_impact_stillness_s = 10.0
    for minute in range(1, 601):
        state.dt_min = float(minute)
        alert = engine.classify(state)
        if alert is not None and alert.severity == "P1":
            return float(minute)
    return float("nan")


def simulate_emergency_nights(rng: np.random.Generator) -> dict[str, Any]:
    kinds = ("wristband_sos", "fall_impact_stillness", "incapacitation")
    probs = (0.2, 0.3, 0.5)
    learned: list[float] = []
    for person in range(PEOPLE):
        device = f"sim-person-{person}"
        learner = LearnedBathroomTime(":memory:")
        for _trip in range(NORMAL_NIGHTS):
            learner.record_trip(device, draw_trip_duration(rng))
        learned.append(learner.learned_minutes(device))
        learner.close()

    arms = [f"timer_{timer}" for timer in FIXED_TIMERS] + ["arbor_internet_only", "arbor_full"]
    minutes: dict[str, list[float]] = {arm: [] for arm in arms}
    reached: dict[str, int] = {arm: 0 for arm in arms}
    for person in range(EMERGENCY_NIGHTS):
        kind = str(rng.choice(kinds, p=probs))
        device = f"sim-person-{person}"
        internet_up = bool(rng.random() < 0.90)
        internet_ok = bool(rng.random() < 0.97)
        internet_delay = float(rng.lognormal(math.log(1.0), 0.6))
        gsm_ok = bool(rng.random() < 0.90)
        gsm_delay = float(rng.lognormal(math.log(3.0), 0.5))
        arbor_detect = arbor_detection_minute(kind, learned[person], device)
        for arm in arms:
            if arm.startswith("timer_"):
                detect = float(arm.split("_")[1])
            else:
                detect = arbor_detect
            if math.isnan(detect):
                continue
            if internet_up and internet_ok:
                reached[arm] += 1
                minutes[arm].append(detect + internet_delay)
            elif arm == "arbor_full" and gsm_ok:
                reached[arm] += 1
                minutes[arm].append(detect + gsm_delay)
    return {"reached": reached, "minutes": minutes}


def bootstrap_rate_ci(counts: np.ndarray, rng: np.random.Generator) -> tuple[float, float, float]:
    rates = counts / NORMAL_NIGHTS
    mean = float(rates.mean())
    draws = rng.choice(rates, size=(2000, rates.size), replace=True).mean(axis=1)
    low, high = np.percentile(draws, [2.5, 97.5])
    return mean, float(low), float(high)


def main() -> None:
    rng = np.random.default_rng(SEED)
    normal = simulate_normal_nights(rng)
    emergency = simulate_emergency_nights(rng)
    ci_rng = np.random.default_rng(SEED + 1)
    arms: dict[str, Any] = {}
    for arm, counts in normal.items():
        mean, low, high = bootstrap_rate_ci(counts, ci_rng)
        reached = emergency["reached"][arm]
        deltas = np.array(emergency["minutes"][arm])
        arms[arm] = {
            "false_p1_per_person_per_night": mean,
            "false_p1_ci95": [low, high],
            "emergency_contact_share": reached / EMERGENCY_NIGHTS,
            "minutes_to_contact_median": float(np.median(deltas)) if deltas.size else None,
            "minutes_to_contact_p95": float(np.percentile(deltas, 95)) if deltas.size else None,
        }
    report = {
        "simulated": True,
        "real_model_ran": False,
        "assumptions": ASSUMPTIONS,
        "decision_functions": [
            "services/gateway_stage1/policy_engine.py::PolicyEngine.classify",
            "services/gateway_stage1/bathroom_time.py::LearnedBathroomTime",
        ],
        "arms": arms,
    }
    out = ROOT / "reports" / "simulated_comparison.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(arms, indent=2))
    if arms["arbor_full"]["emergency_contact_share"] < arms["arbor_internet_only"][
        "emergency_contact_share"
    ]:
        raise RuntimeError("full Arbor must reach at least as many emergencies as internet-only")
    if arms["timer_10"]["false_p1_per_person_per_night"] < arms["timer_30"][
        "false_p1_per_person_per_night"
    ]:
        raise RuntimeError("shorter fixed timers cannot produce fewer false P1 alerts")


if __name__ == "__main__":
    main()
