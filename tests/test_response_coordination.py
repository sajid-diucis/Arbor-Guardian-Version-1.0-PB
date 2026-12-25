"""Unit tests for the Response Coordination Agent, rules, MCP server and API."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "response_coordination"))

from agent import MockNotifier, ResponseCoordinator  # noqa: E402
from main import build_test_app  # noqa: E402
from mcp_server import create_response_coordination_mcp  # noqa: E402
from rules import (  # noqa: E402
    ACTION_CONTACT_NEXT_APPROVED,
    ACTION_SEND_APPROVED_UPDATE,
    ACTION_SHARE_CHECKED_ACCOUNT,
    ARTICLE_50_LABEL,
    check_action,
    classify_reply,
)

EVENT = "evt-unit-1"


class FakeStore:
    def __init__(self) -> None:
        self.incidents: dict[str, dict[str, Any]] = {}
        self.replies: list[dict[str, Any]] = []
        self.action_log: list[dict[str, Any]] = []
        self.dedup: set[str] = set()
        self.contacts: dict[str, list[dict[str, Any]]] = {}
        self._reply_id = 0

    async def open_incident(
        self, event_id: str, tenant_id: str, patient_id: str, severity: str
    ) -> dict[str, Any]:
        if event_id not in self.incidents:
            self.incidents[event_id] = {
                "event_id": event_id,
                "incident_id": uuid.uuid4().hex,
                "tenant_id": tenant_id,
                "patient_id": patient_id,
                "severity": severity,
                "status": "OPEN",
                "closed_by": None,
                "next_contact_index": 0,
                "account_shared": False,
                "ack_status": "",
            }
        return self.incidents[event_id]

    async def get_incident(self, event_id: str) -> dict[str, Any] | None:
        return self.incidents.get(event_id)

    async def open_incidents(self) -> list[dict[str, Any]]:
        return [item for item in self.incidents.values() if item["status"] == "OPEN"]

    async def add_reply(
        self, event_id: str, sender: str, role: str, text: str, intent: str
    ) -> dict[str, Any]:
        self._reply_id += 1
        record = {
            "reply_id": self._reply_id,
            "event_id": event_id,
            "sender": sender,
            "role": role,
            "text": text,
            "intent": intent,
            "processed": False,
        }
        self.replies.append(record)
        return record

    async def pending_replies(self, event_id: str) -> list[dict[str, Any]]:
        return [
            item
            for item in self.replies
            if item["event_id"] == event_id and not item["processed"]
        ]

    async def mark_reply_processed(self, reply_id: int) -> None:
        for item in self.replies:
            if item["reply_id"] == reply_id:
                item["processed"] = True

    async def record_action(
        self, event_id: str, action: str, dedup_key: str, detail: dict[str, Any]
    ) -> bool:
        if dedup_key in self.dedup:
            return False
        self.dedup.add(dedup_key)
        self.action_log.append(
            {"event_id": event_id, "action": action, "dedup_key": dedup_key, "detail": detail}
        )
        return True

    async def actions(self, event_id: str) -> list[dict[str, Any]]:
        return [item for item in self.action_log if item["event_id"] == event_id]

    async def approved_contacts(self, patient_id: str) -> list[dict[str, Any]]:
        return self.contacts.get(patient_id, [])

    async def advance_contact_index(self, event_id: str, index: int) -> None:
        self.incidents[event_id]["next_contact_index"] = index

    async def mark_account_shared(self, event_id: str) -> None:
        self.incidents[event_id]["account_shared"] = True

    async def set_ack_status(self, event_id: str, ack_status: str) -> None:
        self.incidents[event_id]["ack_status"] = ack_status

    async def close_incident(self, event_id: str, closed_by: str) -> dict[str, Any] | None:
        incident = self.incidents.get(event_id)
        if incident is None or incident["status"] != "OPEN":
            return None
        incident["status"] = "CLOSED"
        incident["closed_by"] = closed_by
        return incident


def make_store() -> FakeStore:
    store = FakeStore()
    store.contacts["p1"] = [
        {"position": 0, "name": "Rina", "number": "+8801700000001", "channel": "voice",
         "approved": True},
        {"position": 1, "name": "Kamal", "number": "+8801700000002", "channel": "voice",
         "approved": True},
    ]
    return store


async def open_incident(store: FakeStore) -> None:
    await store.open_incident(EVENT, "t", "p1", "P1")


async def test_loop_acts_once_per_reply_until_person_closes() -> None:
    store = make_store()
    notifier = MockNotifier()
    coordinator = ResponseCoordinator(store, notifier)
    await open_incident(store)
    await store.add_reply(EVENT, "+8801700000001", "contact", "1", "ACK")
    await store.add_reply(EVENT, "+8801700000001", "contact", "help", "HELP")
    await store.add_reply(EVENT, "+8801700000001", "contact", "help", "HELP")
    await store.add_reply(EVENT, "+8801700000001", "contact", "help", "HELP")
    await store.add_reply(EVENT, "+8801700000001", "contact", "status", "STATUS")
    await store.add_reply(EVENT, "Dr. Rahman", "caregiver", "close", "CLOSE")

    state = await coordinator.run_incident(EVENT, max_cycles=10)
    assert state["closed"] is True
    kinds = [event["kind"] for event in notifier.events]
    assert kinds == ["update", "contact", "contact", "account"]
    assert notifier.events[1]["number"] == "+8801700000001"
    assert notifier.events[2]["number"] == "+8801700000002"
    assert ARTICLE_50_LABEL in notifier.events[3]["text"]
    incident = await store.get_incident(EVENT)
    assert incident is not None
    assert incident["status"] == "CLOSED"
    assert incident["closed_by"] == "Dr. Rahman"

    before = len(notifier.events)
    await store.add_reply(EVENT, "+8801700000001", "contact", "help", "HELP")
    await coordinator.run_incident(EVENT, max_cycles=4)
    assert len(notifier.events) == before


async def test_repeated_event_handled_once() -> None:
    store = make_store()
    first = await store.open_incident(EVENT, "t", "p1", "P1")
    second = await store.open_incident(EVENT, "t", "p1", "P1")
    assert first["incident_id"] == second["incident_id"]
    assert len(store.incidents) == 1
    detail = {"update_id": "ack_received"}
    assert await store.record_action(EVENT, ACTION_SEND_APPROVED_UPDATE, "k1", detail)
    assert not await store.record_action(EVENT, ACTION_SEND_APPROVED_UPDATE, "k1", detail)


async def test_restart_continues_from_persisted_state() -> None:
    store = make_store()
    await open_incident(store)
    notifier_one = MockNotifier()
    await store.add_reply(EVENT, "x", "contact", "help", "HELP")
    await ResponseCoordinator(store, notifier_one).run_incident(EVENT, max_cycles=2)
    assert notifier_one.events[0]["number"] == "+8801700000001"

    notifier_two = MockNotifier()
    await store.add_reply(EVENT, "x", "contact", "help", "HELP")
    await ResponseCoordinator(store, notifier_two).run_incident(EVENT, max_cycles=2)
    assert notifier_two.events[0]["number"] == "+8801700000002"
    assert (await store.get_incident(EVENT))["next_contact_index"] == 2


async def test_wait_when_no_replies() -> None:
    store = make_store()
    notifier = MockNotifier()
    await open_incident(store)
    state = await ResponseCoordinator(store, notifier).run_incident(EVENT, max_cycles=3)
    assert notifier.events == []
    assert state["closed"] is False
    assert await store.actions(EVENT) == []


def test_rules_fail_closed() -> None:
    assert not check_action("DELAY_ALERT", {}).allowed
    assert not check_action("CANCEL_ALERT", {}).allowed
    assert not check_action(ACTION_SEND_APPROVED_UPDATE, {"update_id": "free_text"}).allowed
    medical = {"update_id": "ack_received", "text_en": "take your medication 5 mg", "text_bn": ""}
    assert not check_action(ACTION_SEND_APPROVED_UPDATE, medical).allowed
    unapproved = {"contact": {"approved": False, "number": "+8801"}}
    assert not check_action(ACTION_CONTACT_NEXT_APPROVED, unapproved).allowed
    assert not check_action(ACTION_SHARE_CHECKED_ACCOUNT, {"text": "no label"}).allowed
    assert not check_action("CLOSE", {"closed_by": "  "}).allowed
    good = {"contact": {"approved": True, "number": "+8801"}}
    assert check_action(ACTION_CONTACT_NEXT_APPROVED, good).allowed


def test_reply_classification() -> None:
    assert classify_reply("1") == "ACK"
    assert classify_reply("HELP") == "HELP"
    assert classify_reply("status") == "STATUS"
    assert classify_reply("resolved") == "CLOSE"
    assert classify_reply("random text") == "NONE"


async def call_tool(mcp: Any, name: str, args: dict[str, Any]) -> Any:
    result = await mcp.call_tool(name, args)
    if isinstance(result, tuple):
        result = result[0]
    parsed = [json.loads(block.text) for block in result]
    return parsed[0] if len(parsed) == 1 else parsed


async def test_mcp_server_tools() -> None:
    store = make_store()
    notifier = MockNotifier()
    await open_incident(store)
    mcp = create_response_coordination_mcp(store, notifier)

    status = await call_tool(mcp, "get_response_status", {"event_id": EVENT})
    assert status["status"] == "OPEN"
    contacts = await call_tool(mcp, "list_approved_contacts", {"patient_id": "p1"})
    assert [item["number"] for item in contacts] == ["+8801700000001", "+8801700000002"]

    sent = await call_tool(
        mcp, "send_approved_update", {"event_id": EVENT, "update_id": "ack_received"}
    )
    assert sent["sent"] is True
    again = await call_tool(
        mcp, "send_approved_update", {"event_id": EVENT, "update_id": "ack_received"}
    )
    assert again["sent"] is False
    rejected = await call_tool(
        mcp, "send_approved_update", {"event_id": EVENT, "update_id": "free_text"}
    )
    assert rejected["sent"] is False

    first = await call_tool(mcp, "contact_next_approved", {"event_id": EVENT})
    assert first["contacted"] is True and first["number"] == "+8801700000001"
    second = await call_tool(mcp, "contact_next_approved", {"event_id": EVENT})
    assert second["contacted"] is True and second["number"] == "+8801700000002"
    third = await call_tool(mcp, "contact_next_approved", {"event_id": EVENT})
    assert third["contacted"] is False

    status = await call_tool(mcp, "get_response_status", {"event_id": EVENT})
    assert status["next_contact_index"] == 2
    assert len(status["actions"]) == 3
    missing = await call_tool(mcp, "get_response_status", {"event_id": "nope"})
    assert missing["status"] == "NOT_FOUND"


async def test_http_endpoints_reply_and_close() -> None:
    store = make_store()
    notifier = MockNotifier()
    app = build_test_app(store, notifier)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        opened = await client.post(
            "/api/v1/response/incident",
            json={"event_id": EVENT, "tenant_id": "t", "patient_id": "p1", "severity": "P1"},
        )
        assert opened.status_code == 200
        replied = await client.post(
            "/api/v1/response/reply",
            json={"event_id": EVENT, "sender": "+8801700000001", "text": "1"},
        )
        assert replied.status_code == 200
        status = await client.get(f"/api/v1/response/status/{EVENT}")
        assert status.status_code == 200
        body = status.json()
        assert body["incident"]["status"] == "OPEN"
        assert any(
            item["action"] == ACTION_SEND_APPROVED_UPDATE for item in body["actions"]
        )
        assert notifier.events[0]["kind"] == "update"

        bad = await client.post("/api/v1/response/reply", json={"text": "1"})
        assert bad.status_code == 422
        closed = await client.post(
            "/api/v1/response/close", json={"event_id": EVENT, "closed_by": "Dr. Rahman"}
        )
        assert closed.status_code == 200
        assert closed.json()["status"] == "CLOSED"
        assert closed.json()["closed_by"] == "Dr. Rahman"
        missing = await client.get("/api/v1/response/status/unknown")
        assert missing.status_code == 404
