from __future__ import annotations

from dataclasses import dataclass

ATTENDED_DAYTIME = "ATTENDED_DAYTIME"


class NighttimeSemgBlockedError(RuntimeError):
    """Raised for in-bed or nocturnal sEMG activation attempts."""


@dataclass(frozen=True)
class SemgGateDecision:
    allowed: bool
    reason: str


def evaluate_semg_gate(
    session_mode: str, bed_present: bool, is_night: bool
) -> SemgGateDecision:
    """sEMG is researched only while attended and explicitly out of bed during the day.

    Nighttime (`is_night=True`) and in-bed (`bed_present=True`) activation is a hard
    block per PDPA 2026 and the attended-only facial sEMG invariant.
    """
    if is_night:
        return SemgGateDecision(False, "nighttime_semg_blocked")
    if bed_present:
        return SemgGateDecision(False, "in_bed_semg_blocked")
    if session_mode != ATTENDED_DAYTIME:
        return SemgGateDecision(False, "unattended_session_semg_blocked")
    return SemgGateDecision(True, "attended_daytime_allowed")


def assert_semg_allowed(session_mode: str, bed_present: bool, is_night: bool) -> None:
    decision = evaluate_semg_gate(session_mode, bed_present, is_night)
    if not decision.allowed:
        raise NighttimeSemgBlockedError(decision.reason)
