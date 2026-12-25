"""care_pathway must take tenant and patient from the v1/{tenant}/{patient}/ topic."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "care_pathway"))

import services.care_pathway.main as care_main  # noqa: E402


class FakePool:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def execute(self, query: str, *args: Any) -> None:
        self.calls.append((query, args))


class FakeStore:
    def __init__(self) -> None:
        self.pool = FakePool()
        self.events: list[dict[str, Any]] = []

    async def record_event(self, **kwargs: Any) -> dict[str, Any]:
        self.events.append(kwargs)
        return kwargs


async def test_telemetry_takes_tenant_and_patient_from_topic() -> None:
    store = FakeStore()
    await care_main.record_telemetry_message(
        store, "v1/t1/p1/telemetry/canonical", {"device_id": "dev-1", "seq_no": 7}
    )
    assert len(store.pool.calls) == 1
    query, args = store.pool.calls[0]
    assert "INSERT INTO telemetry_epochs" in query
    assert args[0] == "p1"
    assert args[1] == "dev-1"
    stored = json.loads(args[7])
    assert stored["tenant_id"] == "t1"


async def test_topic_identity_overrides_mismatched_payload() -> None:
    store = FakeStore()
    await care_main.record_telemetry_message(
        store,
        "v1/t2/p2/telemetry/canonical",
        {"device_id": "dev-2", "patient_id": "wrong", "tenant_id": "wrong"},
    )
    assert len(store.pool.calls) == 1
    _query, args = store.pool.calls[0]
    assert args[0] == "p2"
    assert json.loads(args[7])["tenant_id"] == "t2"


async def test_device_id_never_comes_from_tenant_segment() -> None:
    store = FakeStore()
    await care_main.record_telemetry_message(
        store, "v1/t1/p1/telemetry/canonical", {"seq_no": 1}
    )
    assert not store.pool.calls


async def test_classified_takes_tenant_and_patient_from_topic() -> None:
    store = FakeStore()
    await care_main.record_classified_message(
        store,
        "v1/t1/p1/events/acute",
        {"event_id": "evt-1", "severity": "P1", "code": "P1_ESCALATION"},
    )
    assert len(store.events) == 1
    event = store.events[0]
    assert event["patient_id"] == "p1"
    assert event["payload"]["tenant_id"] == "t1"
    assert event["payload"]["severity"] == "P1"
