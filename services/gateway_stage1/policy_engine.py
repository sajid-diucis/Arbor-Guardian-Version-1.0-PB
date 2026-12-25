from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

PRECEDENCE_RANK: dict[str, int] = {"P1": 0, "P2": 1, "P4": 2, "P3": 3}


def steadman_heat_index_c(temp_c: float, rh_pct: float) -> float:
    temp_f = temp_c * 9.0 / 5.0 + 32.0
    t = temp_f
    r = rh_pct
    hi_f = (
        -42.379
        + 2.04901523 * t
        + 10.14333127 * r
        - 0.22475541 * t * r
        - 6.83783e-3 * t ** 2
        - 5.481717e-2 * r ** 2
        + 1.22874e-3 * t ** 2 * r
        + 8.5282e-4 * t * r ** 2
        - 1.99e-6 * t ** 2 * r ** 2
    )
    return (hi_f - 32.0) * 5.0 / 9.0


@dataclass(frozen=True)
class AlertDetail:
    severity: str
    code: str
    reason: str
    policy_hash: str
    voice: bool = True
    sms: bool = True
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class GatewayState:
    device_id: str
    bed_present: bool = False
    session_mode: str = "ATTENDED_DAYTIME"
    wristband_sos: bool = False
    wristband_fall_detected: bool = False
    acoustic_event: str = "none"
    acoustic_impact: bool = False
    post_impact_stillness_s: float = 0.0
    vocal_distress_s: float = 0.0
    bangla_help_kws: bool = False
    dt_min: float = 0.0
    t_i95_min: float = 15.0
    p2_check_answered: bool = False
    emg_contact_ok: bool = False
    emg_distress_prob: float = 0.0
    emg_distress_duration_s: float = 0.0
    temp_c: float = 28.0
    humidity_pct: float | None = None
    seven_day_norm_c: float = 28.0
    cusum_p4_trigger: bool = False


class PolicyEngine:
    """Strict precedence P1 > P2 > P4 > P3.

    P1/P2 are never rate-limited or suppressed by privacy pause or profiling
    opt-out here; REVOKED consent still rejects every event (including P1/P2)
    with 403 at ingestion.
    """

    HEAT_HIGH_WINDOW = timedelta(hours=12)

    def __init__(self, policy_hash: str) -> None:
        self.policy_hash = policy_hash
        self._t_i95_history: dict[str, list[float]] = {}
        self._p2_check_issued: set[str] = set()
        self._heat_high_last: dict[str, datetime] = {}
        self._heat_digest_last: dict[str, Any] = {}

    def update_t_i95(self, duration_min: float, device_id: str = "default") -> None:
        self._t_i95_history.setdefault(str(device_id), []).append(float(duration_min))

    def reset_episode(self, device_id: str) -> None:
        """Clear per-episode P2_CHECK state so the next night can check again."""
        self._p2_check_issued.discard(str(device_id))

    def rolling_t_i95(self, device_id: str = "default") -> float:
        history = self._t_i95_history.get(str(device_id), [])
        if len(history) < 3:
            return 15.0
        return float(np.percentile(history, 95))

    def classify(self, state: GatewayState, now: datetime | None = None) -> AlertDetail | None:
        current = now or datetime.now(UTC)
        t_i95 = state.t_i95_min if state.t_i95_min > 0.0 else self.rolling_t_i95(state.device_id)
        alerts: list[AlertDetail] = []

        p2_check = self._p2_check(state, t_i95)
        if p2_check is not None:
            alerts.append(p2_check)

        heat = self._heat_alert(state, current)
        if heat is not None:
            alerts.append(heat)

        if state.cusum_p4_trigger:
            alerts.append(
                AlertDetail(
                    "P4",
                    "RESTLESSNESS_CUSUM_P4",
                    "nightly standardized restlessness CUSUM reached threshold",
                    self.policy_hash,
                    voice=False,
                    sms=False,
                )
            )

        p2_alert = self._p2_alert(state)
        if p2_alert is not None:
            alerts.append(p2_alert)

        p1_alert = self._p1_alert(state, t_i95)
        if p1_alert is not None:
            alerts.append(p1_alert)

        if not alerts:
            return None
        return max(alerts, key=lambda item: -PRECEDENCE_RANK[item.severity])

    def _p2_check(self, state: GatewayState, t_i95: float) -> AlertDetail | None:
        condition = (
            not state.bed_present
            and state.dt_min > max(8.0, 0.75 * t_i95)
            and state.acoustic_event == "none"
            and not state.wristband_fall_detected
        )
        if not condition or state.device_id in self._p2_check_issued:
            return None
        self._p2_check_issued.add(state.device_id)
        return AlertDetail(
            "P2",
            "P2_CHECK",
            "nocturnal bathroom window exceeded; local audio check only",
            self.policy_hash,
            voice=False,
            sms=False,
        )

    def _p1_alert(self, state: GatewayState, t_i95: float) -> AlertDetail | None:
        daytime_fall = (
            not state.bed_present
            and state.wristband_fall_detected
            and state.session_mode == "ATTENDED_DAYTIME"
        )
        condition_a = state.wristband_sos or daytime_fall
        condition_b = not state.bed_present and (
            state.bangla_help_kws
            or (state.acoustic_impact and state.post_impact_stillness_s >= 10.0)
            or state.vocal_distress_s >= 3.0
        )
        condition_c = (
            not state.bed_present
            and state.dt_min > max(t_i95 + 5.0, 18.0)
            and state.device_id in self._p2_check_issued
            and not state.p2_check_answered
        )
        if not (condition_a or condition_b or condition_c):
            return None
        return AlertDetail(
            "P1",
            "P1_ESCALATION",
            "acute emergency escalation",
            self.policy_hash,
            voice=True,
            sms=True,
        )

    def has_acute_signal(self, state: GatewayState) -> bool:
        """Return True when an independent emergency signal exists (not absence time alone)."""
        daytime_fall = (
            not state.bed_present
            and state.wristband_fall_detected
            and state.session_mode == "ATTENDED_DAYTIME"
        )
        return state.wristband_sos or daytime_fall or (
            not state.bed_present
            and (
                state.bangla_help_kws
                or (state.acoustic_impact and state.post_impact_stillness_s >= 10.0)
                or state.vocal_distress_s >= 3.0
            )
        )

    def _p2_alert(self, state: GatewayState) -> AlertDetail | None:
        condition_a = state.bed_present and (
            state.bangla_help_kws or state.vocal_distress_s >= 3.0
        )
        emg_allowed = (
            not state.bed_present and state.session_mode == "ATTENDED_DAYTIME"
        )
        condition_b = (
            emg_allowed
            and state.emg_contact_ok
            and state.emg_distress_prob >= 0.85
            and state.emg_distress_duration_s >= 5.0
        )
        if not (condition_a or condition_b):
            return None
        reason = "in-bed distress audio" if condition_a else "attended daytime facial sEMG distress"
        return AlertDetail(
            "P2",
            "P2_ALERT",
            reason,
            self.policy_hash,
            voice=True,
            sms=True,
        )

    def _heat_alert(self, state: GatewayState, now: datetime) -> AlertDetail | None:
        rh = state.humidity_pct if state.humidity_pct is not None else 75.0
        heat_index = steadman_heat_index_c(state.temp_c, rh)
        high = (
            state.temp_c >= 33.0
            or heat_index >= 38.0
            or state.temp_c >= state.seven_day_norm_c + 2.5
        )
        if high:
            last = self._heat_high_last.get(state.device_id)
            if last is not None and now - last < self.HEAT_HIGH_WINDOW:
                return None
            self._heat_high_last[state.device_id] = now
            return AlertDetail(
                "P4",
                "ENV_HEAT_ADVISORY_HIGH",
                "Dhaka heat advisory high",
                self.policy_hash,
                voice=False,
                sms=True,
            )
        if state.temp_c < 29.5:
            return AlertDetail(
                "P3",
                "ENV_HEAT_MILD",
                "mild environmental attribution only",
                self.policy_hash,
                voice=False,
                sms=False,
            )
        if 29.5 <= state.temp_c < 33.0 and heat_index < 38.0:
            today = now.date()
            if self._heat_digest_last.get(state.device_id) == today:
                return None
            self._heat_digest_last[state.device_id] = today
            return AlertDetail(
                "P4",
                "ENV_HEAT_DIGEST",
                "once-per-day heat digest",
                self.policy_hash,
                voice=False,
                sms=False,
            )
        return None
