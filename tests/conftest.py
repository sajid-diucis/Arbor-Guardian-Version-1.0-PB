from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.models import SessionMode, Severity, TelemetryEvent
from app.policy import GatePolicy, compute_policy_hash, generate_keypair, sign_policy


@pytest.fixture
def signed_policy() -> GatePolicy:
    private_pem, public_pem = generate_keypair()
    return GatePolicy(
        expected_hash=compute_policy_hash(),
        public_key_pem=public_pem,
        signature_hex=sign_policy(private_pem),
        require_signature=True,
    )


@pytest.fixture
def unsigned_policy() -> GatePolicy:
    return GatePolicy(expected_hash=compute_policy_hash(), require_signature=False)


def make_event(
    severity: Severity = Severity.P4,
    session_mode: SessionMode = SessionMode.ATTENDED_DAYTIME,
    bed_present: bool = False,
    privacy_paused: bool = False,
    profiling_opt_out: bool = False,
    offline_dispatched: bool = False,
    event_id: str = "evt-1",
) -> TelemetryEvent:
    return TelemetryEvent(
        event_id=event_id,
        device_id="dev-1",
        occurred_at=datetime.now(timezone.utc),
        severity=severity,
        event_type="WELLNESS",
        session_mode=session_mode,
        bed_present=bed_present,
        privacy_paused=privacy_paused,
        profiling_opt_out=profiling_opt_out,
        offline_dispatched=offline_dispatched,
        biometrics={},
        metadata={},
    )
