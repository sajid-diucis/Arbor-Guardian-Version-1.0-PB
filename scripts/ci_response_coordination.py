#!/usr/bin/env python3
"""Docker e2e driver: Response Coordination Agent with fake replies.

Phase main: alert -> fake ACK/help/status replies -> one action each, repeats once.
Phase resume: after a container restart, state persists, close stops the loop.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Any

import aiomqtt
import httpx

BASE_URL = os.getenv("RESPONSE_URL", "http://127.0.0.1:8004")
MQTT_HOST = os.getenv("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
EVENT_ID = "evt-r-coord-1"
PATIENT = "p-r"


async def wait_health(http: httpx.AsyncClient) -> None:
    for _ in range(60):
        try:
            response = await http.get("/health")
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1.0)
    raise RuntimeError("response coordination service did not become healthy")


async def publish(mqtt: aiomqtt.Client, suffix: str, payload: dict[str, Any]) -> None:
    await mqtt.publish(f"v1/t/{PATIENT}/{suffix}", payload=json.dumps(payload), qos=1)
    await asyncio.sleep(0.3)


async def get_status(http: httpx.AsyncClient) -> dict[str, Any]:
    response = await http.get(f"/api/v1/response/status/{EVENT_ID}")
    if response.status_code == 404:
        return {}
    response.raise_for_status()
    return dict(response.json())


async def wait_for(
    http: httpx.AsyncClient, predicate: Any, timeout_s: float = 20.0
) -> dict[str, Any]:
    deadline = asyncio.get_event_loop().time() + timeout_s
    while asyncio.get_event_loop().time() < deadline:
        status = await get_status(http)
        if status and predicate(status):
            return status
        await asyncio.sleep(0.3)
    last = await get_status(http)
    raise RuntimeError(f"condition not met within {timeout_s}s; last status: {last}")


def action_count(status: dict[str, Any], action: str) -> int:
    return sum(1 for item in status.get("actions", []) if item["action"] == action)


def classified_payload() -> dict[str, Any]:
    return {
        "event_id": EVENT_ID,
        "tenant_id": "t",
        "patient_id": PATIENT,
        "severity": "P1",
        "code": "P1_ESCALATION",
        "policy_hash": "sha256:ci",
    }


async def phase_main(mqtt: aiomqtt.Client, http: httpx.AsyncClient) -> None:
    await publish(mqtt, "safety/classified", classified_payload())
    await publish(mqtt, "safety/classified", classified_payload())
    status = await wait_for(
        http, lambda item: item.get("incident", {}).get("status") == "OPEN"
    )
    incident = status["incident"]
    if incident["event_id"] != EVENT_ID or incident["severity"] != "P1":
        raise RuntimeError(f"[RESPONSE MAIN] wrong incident: {incident}")

    await publish(
        mqtt, "response/reply",
        {"event_id": EVENT_ID, "sender": "+8801700000001", "role": "contact", "text": "1"},
    )
    await wait_for(http, lambda item: action_count(item, "SEND_APPROVED_UPDATE") == 1)

    await publish(
        mqtt, "response/reply",
        {"event_id": EVENT_ID, "sender": "+8801700000001", "role": "contact", "text": "help"},
    )
    await wait_for(http, lambda item: action_count(item, "CONTACT_NEXT_APPROVED") == 1)
    await publish(
        mqtt, "response/reply",
        {"event_id": EVENT_ID, "sender": "+8801700000001", "role": "contact", "text": "help"},
    )
    await wait_for(http, lambda item: action_count(item, "CONTACT_NEXT_APPROVED") == 2)
    await publish(
        mqtt, "response/reply",
        {"event_id": EVENT_ID, "sender": "+8801700000001", "role": "contact", "text": "help"},
    )
    await asyncio.sleep(1.5)

    await publish(
        mqtt, "response/reply",
        {"event_id": EVENT_ID, "sender": "+8801700000001", "role": "contact", "text": "status"},
    )
    status = await wait_for(http, lambda item: action_count(item, "SHARE_CHECKED_ACCOUNT") == 1)
    account = next(
        item for item in status["actions"] if item["action"] == "SHARE_CHECKED_ACCOUNT"
    )
    detail = account["detail"]
    if isinstance(detail, str):
        detail = json.loads(detail)
    text = str(detail.get("text", ""))
    if "Article 50" not in text or "not medical advice" not in text:
        raise RuntimeError(f"[RESPONSE MAIN] account missing disclosure: {text}")

    await publish(mqtt, "safety/classified", classified_payload())
    await asyncio.sleep(1.5)
    status = await get_status(http)
    counts = {
        "SEND_APPROVED_UPDATE": action_count(status, "SEND_APPROVED_UPDATE"),
        "CONTACT_NEXT_APPROVED": action_count(status, "CONTACT_NEXT_APPROVED"),
        "SHARE_CHECKED_ACCOUNT": action_count(status, "SHARE_CHECKED_ACCOUNT"),
    }
    if counts != {
        "SEND_APPROVED_UPDATE": 1,
        "CONTACT_NEXT_APPROVED": 2,
        "SHARE_CHECKED_ACCOUNT": 1,
    }:
        raise RuntimeError(f"[RESPONSE MAIN] repeated event re-ran actions: {counts}")
    if status["incident"]["status"] != "OPEN":
        raise RuntimeError("[RESPONSE MAIN] agent must not close or cancel the alert itself")
    print(
        "[RESPONSE MAIN] alert -> update once, two approved contacts, "
        "checked account, repeats once"
    )


async def phase_resume(mqtt: aiomqtt.Client, http: httpx.AsyncClient) -> None:
    status = await wait_for(http, lambda item: item.get("incident", {}).get("status") == "OPEN")
    if action_count(status, "CONTACT_NEXT_APPROVED") != 2:
        raise RuntimeError("[RESPONSE RESUME] contact index did not survive restart")
    await publish(
        mqtt, "response/reply",
        {"event_id": EVENT_ID, "sender": "+8801700000001", "role": "contact", "text": "help"},
    )
    await asyncio.sleep(1.5)
    status = await get_status(http)
    if action_count(status, "CONTACT_NEXT_APPROVED") != 2:
        raise RuntimeError("[RESPONSE RESUME] contacted beyond the persisted roster index")

    await publish(mqtt, "response/close", {"event_id": EVENT_ID, "closed_by": "Dr. Rahman"})
    status = await wait_for(
        http, lambda item: item.get("incident", {}).get("status") == "CLOSED"
    )
    if status["incident"]["closed_by"] != "Dr. Rahman":
        raise RuntimeError("[RESPONSE RESUME] close must record the person")
    before = len(status["actions"])
    await publish(
        mqtt, "response/reply",
        {"event_id": EVENT_ID, "sender": "+8801700000001", "role": "contact", "text": "help"},
    )
    await asyncio.sleep(1.5)
    status = await get_status(http)
    if len(status["actions"]) != before:
        raise RuntimeError("[RESPONSE RESUME] loop must stop after a person closes the incident")
    print(
        "[RESPONSE RESUME] state survived restart; person closed the incident; "
        "loop stopped"
    )


async def run(phase: str) -> int:
    async with aiomqtt.Client(hostname=MQTT_HOST, port=MQTT_PORT) as mqtt:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=10.0) as http:
            await wait_health(http)
            if phase == "main":
                await phase_main(mqtt, http)
            else:
                await phase_resume(mqtt, http)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["main", "resume"], default="main")
    args = parser.parse_args()
    return asyncio.run(run(args.phase))


if __name__ == "__main__":
    raise SystemExit(main())
