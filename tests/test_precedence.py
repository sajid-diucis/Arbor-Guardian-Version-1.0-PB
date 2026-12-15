from __future__ import annotations

from app.models import Severity
from app.precedence import gate_allowed, is_critical, severity_rank, takes_priority
from tests.conftest import make_event


def test_precedence_order() -> None:
    assert severity_rank(Severity.P1) < severity_rank(Severity.P2)
    assert severity_rank(Severity.P2) < severity_rank(Severity.P4)
    assert severity_rank(Severity.P4) < severity_rank(Severity.P3)
    assert takes_priority(Severity.P1, Severity.P3)
    assert is_critical(Severity.P1) and is_critical(Severity.P2)
    assert not is_critical(Severity.P3) and not is_critical(Severity.P4)


def test_critical_never_suppressed() -> None:
    for severity in (Severity.P1, Severity.P2):
        event = make_event(severity=severity, privacy_paused=True, profiling_opt_out=True)
        assert gate_allowed(event, rate_limited=True, profiling_opt_out=True)


def test_noncritical_suppressible() -> None:
    for severity in (Severity.P3, Severity.P4):
        event = make_event(severity=severity, privacy_paused=True)
        assert not gate_allowed(event)
        event = make_event(severity=severity, profiling_opt_out=True)
        assert not gate_allowed(event, profiling_opt_out=True)
        assert not gate_allowed(make_event(severity=severity), rate_limited=True)
