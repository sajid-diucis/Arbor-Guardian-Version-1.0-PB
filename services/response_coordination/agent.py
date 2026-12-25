from __future__ import annotations

import json
from typing import Any, Protocol

from rules import (
    ACTION_CLOSE,
    ACTION_CONTACT_NEXT_APPROVED,
    ACTION_SEND_APPROVED_UPDATE,
    ACTION_SHARE_CHECKED_ACCOUNT,
    ACTION_WAIT,
    APPROVED_UPDATES,
    ARTICLE_50_LABEL,
    build_checked_account,
    check_action,
)


class Notifier(Protocol):
    async def send_update(self, incident: dict[str, Any], text_en: str, text_bn: str) -> None: ...

    async def contact(self, incident: dict[str, Any], contact: dict[str, Any]) -> None: ...

    async def share_account(self, incident: dict[str, Any], text: str) -> None: ...


class MockNotifier:
    """In-memory notifier for the zero-cost Docker/CI stack."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def send_update(self, incident: dict[str, Any], text_en: str, text_bn: str) -> None:
        self.events.append({"kind": "update", "event_id": incident["event_id"], "text_en": text_en})
        print(f"MOCK_RESPONSE update {incident['event_id']} {text_en}", flush=True)

    async def contact(self, incident: dict[str, Any], contact: dict[str, Any]) -> None:
        self.events.append(
            {"kind": "contact", "event_id": incident["event_id"], "number": contact["number"]}
        )
        print(f"MOCK_RESPONSE contact {incident['event_id']} {contact['number']}", flush=True)

    async def share_account(self, incident: dict[str, Any], text: str) -> None:
        self.events.append({"kind": "account", "event_id": incident["event_id"], "text": text})
        print(f"MOCK_RESPONSE account {incident['event_id']} {text}", flush=True)


class MqttNotifier:
    def __init__(self, client: Any, mock: MockNotifier | None = None) -> None:
        self.client = client
        self.mock = mock

    async def _publish(self, incident: dict[str, Any], payload: dict[str, Any]) -> None:
        topic = (
            f"v1/{incident['tenant_id']}/{incident['patient_id']}/response/action"
        )
        await self.client.publish(topic, payload=json.dumps(payload, default=str), qos=1)

    async def send_update(self, incident: dict[str, Any], text_en: str, text_bn: str) -> None:
        if self.mock is not None:
            await self.mock.send_update(incident, text_en, text_bn)
        await self._publish(
            incident,
            {
                "kind": "update",
                "event_id": incident["event_id"],
                "text_en": text_en,
                "text_bn": text_bn,
                "disclosure": ARTICLE_50_LABEL,
            },
        )

    async def contact(self, incident: dict[str, Any], contact: dict[str, Any]) -> None:
        if self.mock is not None:
            await self.mock.contact(incident, contact)
        await self._publish(
            incident,
            {
                "kind": "contact",
                "event_id": incident["event_id"],
                "number": contact["number"],
                "name": contact.get("name", ""),
            },
        )

    async def share_account(self, incident: dict[str, Any], text: str) -> None:
        if self.mock is not None:
            await self.mock.share_account(incident, text)
        await self._publish(
            incident,
            {"kind": "account", "event_id": incident["event_id"], "text": text},
        )


class ResponseCoordinator:
    """LangGraph loop: read replies -> choose one action -> rule check -> act -> wait.

    Deterministic nodes only (no LLM). The loop never delays or cancels an alert;
    it repeats until a person closes the incident, and all state lives in
    PostgreSQL so it continues after restart.
    """

    def __init__(self, store: Any, notifier: Notifier, max_cycles: int = 6) -> None:
        self.store = store
        self.notifier = notifier
        self.max_cycles = max_cycles
        self.graph = self._build_graph()

    def _build_graph(self) -> Any:
        from langgraph.graph import END, StateGraph

        graph = StateGraph(dict)  # type: ignore[type-var]
        graph.add_node("read_replies", self._read_replies)  # type: ignore[type-var]
        graph.add_node("choose_action", self._choose_action)  # type: ignore[type-var]
        graph.add_node("rule_check", self._rule_check)  # type: ignore[type-var]
        graph.add_node("act", self._act)  # type: ignore[type-var]
        graph.add_node("wait", self._wait)  # type: ignore[type-var]
        graph.set_entry_point("read_replies")
        graph.add_conditional_edges(
            "read_replies",
            lambda state: "closed" if state.get("closed") else "choose",
            {"closed": END, "choose": "choose_action"},
        )
        graph.add_edge("choose_action", "rule_check")
        graph.add_edge("rule_check", "act")
        graph.add_edge("act", "wait")
        graph.add_conditional_edges(
            "wait",
            lambda state: (
                "closed"
                if state.get("closed") or state.get("cycles", 0) >= state.get("max_cycles", 6)
                else "again"
            ),
            {"closed": END, "again": "read_replies"},
        )
        return graph.compile()

    async def run_incident(self, event_id: str, max_cycles: int | None = None) -> dict[str, Any]:
        state: dict[str, Any] = {
            "event_id": event_id,
            "cycles": 0,
            "max_cycles": max_cycles if max_cycles is not None else self.max_cycles,
            "closed": False,
            "actions": [],
        }
        return await self.graph.ainvoke(state, config={"recursion_limit": 200})

    async def _read_replies(self, state: dict[str, Any]) -> dict[str, Any]:
        incident = await self.store.get_incident(state["event_id"])
        if incident is None or incident["status"] == "CLOSED":
            state["closed"] = True
            state["incident"] = incident
            state["replies"] = []
            return state
        state["incident"] = incident
        state["replies"] = await self.store.pending_replies(state["event_id"])
        return state

    async def _choose_action(self, state: dict[str, Any]) -> dict[str, Any]:
        incident = state["incident"]
        replies = state.get("replies", [])
        reply = replies[0] if replies else None
        state["reply"] = reply
        detail: dict[str, Any] = {}
        if reply is None:
            action = ACTION_WAIT
        elif reply["intent"] == "ACK":
            action = ACTION_SEND_APPROVED_UPDATE
            template = APPROVED_UPDATES["ack_received"]
            detail = {"update_id": "ack_received", "reply_id": reply["reply_id"], **template}
        elif reply["intent"] == "HELP":
            contacts = await self.store.approved_contacts(incident["patient_id"])
            index = int(incident["next_contact_index"])
            contact = contacts[index] if index < len(contacts) else None
            action = ACTION_CONTACT_NEXT_APPROVED
            detail = {"contact": contact, "reply_id": reply["reply_id"]}
        elif reply["intent"] == "STATUS":
            actions_taken = [item["action"] for item in await self.store.actions(state["event_id"])]
            action = ACTION_SHARE_CHECKED_ACCOUNT
            detail = {
                "reply_id": reply["reply_id"],
                "text": build_checked_account(
                    state["event_id"],
                    incident["severity"],
                    actions_taken,
                    incident["ack_status"],
                ),
            }
        elif reply["intent"] == "CLOSE" and reply["role"] in {"caregiver", "human", "family"}:
            action = ACTION_CLOSE
            detail = {"closed_by": reply["sender"], "reply_id": reply["reply_id"]}
        else:
            action = ACTION_WAIT
            if reply is not None:
                detail = {"reply_id": reply["reply_id"]}
        state["action"] = action
        state["detail"] = detail
        return state

    async def _rule_check(self, state: dict[str, Any]) -> dict[str, Any]:
        verdict = check_action(state["action"], state.get("detail", {}))
        state["verdict"] = {"allowed": verdict.allowed, "reason": verdict.reason}
        if not verdict.allowed:
            state["action"] = ACTION_WAIT
        return state

    async def _act(self, state: dict[str, Any]) -> dict[str, Any]:
        incident = state["incident"]
        event_id = state["event_id"]
        action = state["action"]
        detail = state.get("detail", {})
        reply = state.get("reply")
        if action == ACTION_SEND_APPROVED_UPDATE:
            first = await self.store.record_action(
                event_id, action, f"{event_id}:update:{detail['reply_id']}", detail
            )
            if first:
                await self.notifier.send_update(
                    incident, detail["text_en"], detail["text_bn"]
                )
                await self.store.set_ack_status(event_id, "ACK_REPLY")
        elif action == ACTION_CONTACT_NEXT_APPROVED:
            contact = detail.get("contact")
            if contact is not None:
                index = int(incident["next_contact_index"])
                first = await self.store.record_action(
                    event_id, action, f"{event_id}:contact:{index}", detail
                )
                if first:
                    await self.notifier.contact(incident, contact)
                    await self.store.advance_contact_index(event_id, index + 1)
        elif action == ACTION_SHARE_CHECKED_ACCOUNT:
            first = await self.store.record_action(
                event_id, action, f"{event_id}:account", detail
            )
            if first:
                await self.notifier.share_account(incident, detail["text"])
                await self.store.mark_account_shared(event_id)
        elif action == ACTION_CLOSE:
            closed_by = str(detail.get("closed_by", ""))
            first = await self.store.record_action(
                event_id, action, f"{event_id}:close", detail
            )
            if first:
                await self.store.close_incident(event_id, closed_by)
            state["closed"] = True
        if reply is not None:
            await self.store.mark_reply_processed(reply["reply_id"])
        state["actions"].append(action)
        return state

    async def _wait(self, state: dict[str, Any]) -> dict[str, Any]:
        state["cycles"] = int(state.get("cycles", 0)) + 1
        return state
