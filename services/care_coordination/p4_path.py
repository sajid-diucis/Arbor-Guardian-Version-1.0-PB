"""P4 message coordination for the cloud slow path.

Connects the contextual bandit (digest timing/locale/UX tone), the drift
formatter, and care nudges to the P4 digest path. These modules only choose or
format P4 messages; acute P1/P2 input fails closed with an error and never
touches alerts, thresholds, or dispatch.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .bandit_p4 import BanditContext, ContextualBanditP4
from .drift_formatter import DriftBrief, DriftObservation, render_drift_brief
from .nudges import CareNudge, NudgeKind, render_nudge
from .scope import ensure_p4


@dataclass(frozen=True)
class P4MessageBundle:
    patient_id: str
    severity: str
    locale: str
    digest_slot_local: str
    ux_tone: str
    drift_brief: DriftBrief | None
    nudge: CareNudge | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class P4MessageCoordinator:
    """Chooses and formats P4 messages; raises on any non-P4 severity."""

    def __init__(self, bandit: ContextualBanditP4 | None = None) -> None:
        self.bandit = bandit or ContextualBanditP4()

    def compose(
        self,
        *,
        severity: str,
        patient_id: str,
        observations: tuple[DriftObservation, ...] = (),
        nudge_kind: NudgeKind | None = None,
        locale_hint: str = "bn",
        hour_of_day: int = 10,
        heat_tier: str = "NO_ADVISORY",
        sensor_conflict: bool = False,
    ) -> P4MessageBundle:
        ensure_p4(severity)
        decision = self.bandit.select(
            BanditContext(
                patient_id=patient_id,
                locale_hint=locale_hint,
                hour_of_day=hour_of_day,
                severity_scope=severity,
            )
        )
        drift_brief = (
            render_drift_brief(
                observations,
                decision.locale,
                heat_tier=heat_tier,
                sensor_conflict=sensor_conflict,
                severity=severity,
            )
            if observations
            else None
        )
        nudge = (
            render_nudge(nudge_kind, decision.locale, severity=severity)
            if nudge_kind is not None
            else None
        )
        return P4MessageBundle(
            patient_id=patient_id,
            severity=severity,
            locale=decision.locale,
            digest_slot_local=decision.digest_slot_local,
            ux_tone=decision.ux_tone,
            drift_brief=drift_brief,
            nudge=nudge,
        )
