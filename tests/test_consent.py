from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.consent import ConsentManager
from app.models import Severity
from app.precedence import gate_allowed
from tests.conftest import make_event


def test_consent_grant_and_revoke() -> None:
    manager = ConsentManager()
    manager.grant("u1", profiling_opt_out=False)
    assert manager.get("u1") is not None
    assert not manager.is_revoked_at("u1")
    manager.revoke("u1")
    assert manager.is_revoked_at("u1")


def test_consent_live_bound_default() -> None:
    manager = ConsentManager()
    now = datetime.now(timezone.utc)
    assert manager.max_revocation_latency_s == 30
    assert manager.is_live_within_bound(now, now + timedelta(seconds=30))
    assert not manager.is_live_within_bound(now, now + timedelta(seconds=31))


def test_consent_rejects_slow_revocation() -> None:
    with pytest.raises(ValueError):
        ConsentManager(max_revocation_latency_s=31)


def test_critical_bypasses_opt_out() -> None:
    event = make_event(severity=Severity.P1, profiling_opt_out=True)
    assert gate_allowed(event, profiling_opt_out=True)
