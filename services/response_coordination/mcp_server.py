from __future__ import annotations

from typing import Any

from rules import (
    ACTION_CONTACT_NEXT_APPROVED,
    ACTION_SEND_APPROVED_UPDATE,
    APPROVED_UPDATES,
    check_action,
)


def _load_fastmcp() -> Any:
    from mcp.server.fastmcp import FastMCP  # type: ignore[attr-defined]

    return FastMCP


def create_response_coordination_mcp(store: Any, notifier: Any) -> Any:
    FastMCP = _load_fastmcp()
    mcp = FastMCP("response_coordination_mcp")

    @mcp.tool()
    async def get_response_status(event_id: str) -> dict[str, Any]:
        incident = await store.get_incident(event_id)
        if incident is None:
            return {"event_id": event_id, "status": "NOT_FOUND"}
        actions = await store.actions(event_id)
        return {
            "event_id": event_id,
            "incident_id": incident["incident_id"],
            "status": incident["status"],
            "severity": incident["severity"],
            "closed_by": incident["closed_by"],
            "next_contact_index": incident["next_contact_index"],
            "account_shared": incident["account_shared"],
            "ack_status": incident["ack_status"],
            "actions": [
                {"action": item["action"], "detail": item["detail"]} for item in actions
            ],
        }

    @mcp.tool()
    async def list_approved_contacts(patient_id: str) -> list[dict[str, Any]]:
        contacts = await store.approved_contacts(patient_id)
        return [
            {
                "position": item["position"],
                "name": item["name"],
                "number": item["number"],
                "channel": item["channel"],
            }
            for item in contacts
        ]

    @mcp.tool()
    async def send_approved_update(event_id: str, update_id: str) -> dict[str, Any]:
        incident = await store.get_incident(event_id)
        if incident is None or incident["status"] != "OPEN":
            return {"sent": False, "reason": "incident is not open"}
        template = APPROVED_UPDATES.get(update_id)
        if template is None:
            return {"sent": False, "reason": f"update {update_id!r} is not approved"}
        detail = {"update_id": update_id, **template}
        verdict = check_action(ACTION_SEND_APPROVED_UPDATE, detail)
        if not verdict.allowed:
            return {"sent": False, "reason": verdict.reason}
        first = await store.record_action(
            event_id, ACTION_SEND_APPROVED_UPDATE, f"{event_id}:update:mcp:{update_id}", detail
        )
        if first:
            await notifier.send_update(incident, detail["text_en"], detail["text_bn"])
        return {"sent": first, "event_id": event_id, "update_id": update_id}

    @mcp.tool()
    async def contact_next_approved(event_id: str) -> dict[str, Any]:
        incident = await store.get_incident(event_id)
        if incident is None or incident["status"] != "OPEN":
            return {"contacted": False, "reason": "incident is not open"}
        contacts = await store.approved_contacts(incident["patient_id"])
        index = int(incident["next_contact_index"])
        if index >= len(contacts):
            return {"contacted": False, "reason": "no further approved contacts"}
        contact = contacts[index]
        detail = {"contact": contact}
        verdict = check_action(ACTION_CONTACT_NEXT_APPROVED, detail)
        if not verdict.allowed:
            return {"contacted": False, "reason": verdict.reason}
        first = await store.record_action(
            event_id, ACTION_CONTACT_NEXT_APPROVED, f"{event_id}:contact:{index}", detail
        )
        if first:
            await notifier.contact(incident, contact)
            await store.advance_contact_index(event_id, index + 1)
        return {"contacted": first, "event_id": event_id, "number": contact["number"]}

    return mcp
