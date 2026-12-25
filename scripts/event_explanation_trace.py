#!/usr/bin/env python3
"""End-to-end event explanation run against the running Docker CI stack.

Writes reports/event_explanation_trace.json. Simulated data only.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

EXPLANATION_BASE = os.getenv("EVENT_EXPLANATION_URL", "http://127.0.0.1:8002")
CARE_BASE = os.getenv("CARE_PATHWAY_URL", "http://127.0.0.1:8001")
MCP_URL = os.getenv("INCIDENT_EVIDENCE_MCP_URL", "http://127.0.0.1:8003/mcp")
REPORT = Path("reports/event_explanation_trace.json")
INCIDENT_ID = "expl-incident-1"
EVENT_ID = "expl-event-1"
PATIENT_ID = "p1"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def wait_ready() -> None:
    for _ in range(90):
        try:
            if httpx.get(f"{EXPLANATION_BASE}/health", timeout=2.0).status_code == 200:
                return
        except Exception:
            time.sleep(1.0)
    raise SystemExit("event explanation service did not become ready")


def post(base: str, path: str, **payload: Any) -> httpx.Response:
    return httpx.post(f"{base}{path}", json=payload, timeout=30.0)


def load_trace() -> dict[str, Any]:
    if REPORT.exists():
        return json.loads(REPORT.read_text(encoding="utf-8"))
    return {"simulated": True, "steps": [], "consent_cases": {}}


def save_trace(trace: dict[str, Any]) -> None:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def seed_records(alert_time: datetime) -> list[dict[str, Any]]:
    entries = [
        ("bed", "left_bed", -25, {"bed_present": False}),
        ("timer", "P2_CHECK", -10, {"code": "P2_CHECK"}),
        ("timer", "alert", 0, {"severity": "P1", "rule_set": "NIGHT_ABSENCE_P1"}),
        ("cloud", "contact", 2, {"contact_id": "tier1", "status": "answered"}),
        ("reply", "reply", 5, {"contact_id": "tier1", "text": "1"}),
        ("bed", "left_bed", -120, {"bed_present": False}),
    ]
    records = []
    for source, kind, offset, payload in entries:
        response = post(
            CARE_BASE,
            "/internal/events",
            event_id=EVENT_ID,
            patient_id=PATIENT_ID,
            occurred_at=(alert_time + timedelta(minutes=offset)).isoformat(),
            source=source,
            kind=kind,
            payload=payload,
        )
        response.raise_for_status()
        records.append(response.json())
    response = post(
        CARE_BASE,
        "/internal/events",
        event_id="other-event",
        patient_id="p2",
        occurred_at=alert_time.isoformat(),
        source="bed",
        kind="left_bed",
        payload={},
    )
    response.raise_for_status()
    return records


async def mcp_calls() -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async with streamablehttp_client(MCP_URL) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = sorted(tool.name for tool in tools.tools)
            timeline = await session.call_tool(
                "get_incident_timeline", {"incident_id": INCIDENT_ID}
            )
            baseline = await session.call_tool("get_personal_baseline", {})
    timeline_data = json.loads(timeline.content[0].text)
    baseline_data = json.loads(baseline.content[0].text)
    return {"tool_names": names, "timeline": timeline_data, "baseline": baseline_data}


def run_active(trace: dict[str, Any]) -> None:
    wait_ready()
    alert_time = datetime.now(UTC)
    seeded = seed_records(alert_time)
    trace["steps"].append({"step": "seed-records", "count": len(seeded)})

    response = post(EXPLANATION_BASE, "/api/v1/explanations", incident_id=INCIDENT_ID)
    response.raise_for_status()
    explanation = response.json()
    check(explanation["writer"] == "fixed_template", "expected fixed template writer")
    check(explanation["template_fallback"] is True, "template fallback must be reported")
    check(bool(explanation["template_fallback_reason"]), "fallback reason must be reported")
    lines = explanation["lines"]
    check(bool(lines), "explanation has no lines")
    known_ids = {str(item["record_id"]) for item in seeded}
    for item in lines:
        check(bool(item["record_id"]), "line without record_id was published")
        check(str(item["record_id"]) in known_ids, "line cites an unknown record")
        check(bool(item["text_en"]) and bool(item["text_bn"]), "line missing a language")
        check(item["evidence"] in {"Observed", "Inferred", "Unknown"}, "bad evidence label")
        check(bool(item["time"]) and bool(item["source"]), "line missing time or source")
    times = [item["time"] for item in lines]
    check(times == sorted(times), "lines are not in time order")
    check(any(item["evidence"] == "Unknown" for item in lines), "no gap marked Unknown")
    check(any(item["evidence"] == "Inferred" for item in lines), "no inferred line")
    observed_ids = {str(item["record_id"]) for item in lines if item["evidence"] == "Observed"}
    out_of_window = str(seeded[-1]["record_id"])
    check(out_of_window not in observed_ids, "out-of-window record leaked into the account")
    trace["explanation"] = explanation
    trace["steps"].append(
        {
            "step": "explanation",
            "explanation_id": explanation["explanation_id"],
            "lines": len(lines),
            "writer": explanation["writer"],
        }
    )

    intake_response = post(
        CARE_BASE,
        "/api/v1/intake",
        tenant_id="t1",
        patient_id=PATIENT_ID,
        name="Simulated Person",
        age_years=80,
        language="bn",
        contacts=[{"name": "Family Contact", "phone": "+8801000000001"}],
        preferred_clinic="local-test-clinic",
        consent_status="ACTIVE",
    )
    intake_response.raise_for_status()
    intake_id = intake_response.json()["intake_id"]

    mcp_result = asyncio.run(mcp_calls())
    check(
        mcp_result["tool_names"]
        == ["get_incident_timeline", "get_personal_baseline", "search_confirmed_notes"],
        "unexpected MCP tool names",
    )
    timeline = mcp_result["timeline"]
    check(timeline["person_id"] == PATIENT_ID, "MCP person is not server-fixed")
    check(timeline["found"] is True, "MCP timeline did not find the incident")
    check(
        all(str(rec["record_id"]) in known_ids for rec in timeline["records"]),
        "MCP timeline leaked another person's records",
    )
    baseline = mcp_result["baseline"]
    check(baseline["person_id"] == PATIENT_ID, "MCP baseline person is not server-fixed")
    check(baseline["baseline"] is not None, "MCP baseline not found")
    trace["mcp"] = {
        "person_id": timeline["person_id"],
        "tool_names": mcp_result["tool_names"],
        "timeline_records": len(timeline["records"]),
        "baseline_found": baseline["baseline"] is not None,
    }
    trace["steps"].append({"step": "mcp", **trace["mcp"]})

    note_response = post(
        CARE_BASE,
        "/api/v1/referral-notes",
        patient_id=PATIENT_ID,
        incident_id=INCIDENT_ID,
        intake_id=intake_id,
        writer="fixed_template",
    )
    note_response.raise_for_status()
    note = note_response.json()
    account_lines = [
        item for item in note["lines"] if "Event account" in str(item.get("text_en", ""))
    ]
    check(bool(account_lines), "referral note is missing the event account")
    check(
        account_lines[0]["record_id"] == explanation["explanation_id"],
        "account line does not cite the explanation record",
    )
    approve = post(
        CARE_BASE,
        f"/api/v1/referral-notes/{note['note_id']}/approve",
        approved_by="simulated-nurse",
    )
    approve.raise_for_status()
    sent = post(CARE_BASE, f"/api/v1/referral-notes/{note['note_id']}/send")
    sent.raise_for_status()
    bundle_text = json.dumps(sent.json()["fhir"], ensure_ascii=False)
    check("Event account" in bundle_text, "FHIR bundle is missing the event account")
    trace["steps"].append(
        {
            "step": "referral-note",
            "note_id": note["note_id"],
            "account_record_id": account_lines[0]["record_id"],
        }
    )
    trace["consent_cases"]["active"] = "published"
    save_trace(trace)


def run_blocked(case: str, trace: dict[str, Any]) -> None:
    wait_ready()
    response = post(EXPLANATION_BASE, "/api/v1/explanations", incident_id=INCIDENT_ID)
    check(response.status_code == 409, f"consent {case} did not block: {response.text}")
    body = response.json()
    check(body["status"] == "blocked", f"consent {case} status is not blocked")
    check(
        body["block_reason"] == f"consent_{case}",
        f"unexpected block reason for {case}: {body['block_reason']}",
    )
    trace["consent_cases"][case] = "blocked"
    trace["steps"].append(
        {"step": f"consent-{case}", "status": "blocked", "block_reason": body["block_reason"]}
    )
    save_trace(trace)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--consent-case", choices=["active", "revoked", "unknown"], default="active"
    )
    args = parser.parse_args()
    trace = load_trace()
    if args.consent_case == "active":
        run_active(trace)
    else:
        run_blocked(args.consent_case, trace)
    print(json.dumps({"consent_case": args.consent_case, "report": str(REPORT)}))


if __name__ == "__main__":
    main()
