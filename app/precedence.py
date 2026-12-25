from __future__ import annotations

from app.models import CRITICAL_SEVERITIES, SEVERITY_RANK, Severity, TelemetryEvent


def severity_rank(severity: Severity) -> int:
    return SEVERITY_RANK[severity]


def is_critical(severity: Severity) -> bool:
    return severity in CRITICAL_SEVERITIES


def takes_priority(candidate: Severity, incumbent: Severity) -> bool:
    return severity_rank(candidate) < severity_rank(incumbent)


def gate_allowed(
    event: TelemetryEvent, *, rate_limited: bool = False, profiling_opt_out: bool = False
) -> bool:
    """Enforce P1 > P2 > P4 > P3 at the priority gate.

    P1/P2 bypass rate limits, privacy pause and profiling opt-out here, but
    REVOKED consent rejects every event (including P1/P2) with 403 at ingestion.
    """
    if is_critical(event.severity):
        return True
    if rate_limited or event.privacy_paused or profiling_opt_out or event.profiling_opt_out:
        return False
    return True
