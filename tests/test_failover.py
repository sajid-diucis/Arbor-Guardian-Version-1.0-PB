from __future__ import annotations

import pytest

from app.alerting import AlertDispatcher
from app.audit import WormAuditLog
from app.cloud_gate import CloudSafetyGate
from app.local_gate import LocalSafetyGate
from app.models import Severity
from tests.conftest import make_event


@pytest.mark.asyncio
async def test_wan_timeout_sets_offline_dispatched(signed_policy) -> None:
    gate = LocalSafetyGate(signed_policy, wan_timeout_s=0.05)
    event = make_event(severity=Severity.P1)
    decision = await gate.dispatch_to_cloud(event, "http://127.0.0.1:1/v3/cloud/sync")
    assert decision.offline_dispatched


@pytest.mark.asyncio
async def test_cloud_suppresses_offline_failover_duplicate(
    signed_policy, tmp_path
) -> None:
    audit = WormAuditLog(tmp_path / "audit.jsonl")
    dispatcher = AlertDispatcher()
    gate = CloudSafetyGate(signed_policy, audit, dispatcher)
    event = make_event(severity=Severity.P1, offline_dispatched=True)
    receipt = await gate.on_sync(event)
    assert receipt.audited
    assert not receipt.dialed
    assert receipt.duplicate_suppressed


@pytest.mark.asyncio
async def test_dispatcher_deduplicates_same_event() -> None:
    dispatcher = AlertDispatcher()
    event = make_event(severity=Severity.P1)
    await dispatcher.dispatch(event)
    await dispatcher.dispatch(event)
    assert dispatcher._dialed == {event.event_id}
