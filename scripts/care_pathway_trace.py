#!/usr/bin/env python3
"""One end-to-end care pathway run against the running care_pathway service.

Writes reports/care_pathway_trace.json. Simulated data only.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx

BASE = os.getenv("CARE_PATHWAY_URL", "http://127.0.0.1:8001")
REPORT = Path("reports/care_pathway_trace.json")


def wait_ready() -> None:
    for _ in range(60):
        try:
            response = httpx.get(f"{BASE}/health", timeout=2.0)
            if response.status_code == 200:
                return
        except Exception:
            time.sleep(1.0)
    raise SystemExit("care_pathway did not become ready")


def record(path: str, **payload: object) -> dict[str, object]:
    response = httpx.post(f"{BASE}{path}", json=payload, timeout=10.0)
    response.raise_for_status()
    return response.json()


def main() -> None:
    wait_ready()
    steps: list[dict[str, object]] = []

    intake = record(
        "/api/v1/intake",
        tenant_id="t1",
        patient_id="p1",
        name="Simulated Person",
        age_years=80,
        language="bn",
        dialect="Dhaka",
        usual_sleep_time="22:00",
        usual_night_bathroom_trips=1,
        walking_aid="stick",
        past_falls=1,
        hearing_problems=False,
        sight_problems=False,
        conditions_text="high blood pressure (reported by family)",
        allergies_text="penicillin (reported by family)",
        family_question="Should we change anything at night?",
        contacts=[{"name": "Family Contact", "phone": "+8801000000001"}],
        key_holder="Neighbour",
        preferred_clinic="local-test-clinic",
        consent_status="ACTIVE",
    )
    steps.append({"step": "intake", "record_id": intake["intake_id"], "status": "ok"})

    triage = record(
        "/api/v1/danger-signs",
        patient_id="p1",
        answers={
            "chest_pain": "no",
            "trouble_breathing": "no",
            "sudden_weakness_or_slurred_speech": "no",
            "heavy_bleeding": "no",
            "head_injury_after_fall": "no",
            "cannot_be_woken": "no",
        },
    )
    steps.append({"step": "triage", "record_id": triage["report_id"], "result": triage["result"]})

    for item in [
        ("bed", "left_bed", {"bed_present": False}),
        ("timer", "P2_CHECK", {"code": "P2_CHECK"}),
        ("voice", "answer", {"response_intent": "FINE"}),
        ("timer", "alert", {"severity": "P1", "rule_set": "NIGHT_ABSENCE_P1"}),
        ("cloud", "contact", {"contact_id": "tier1", "status": "answered"}),
        ("reply", "reply", {"contact_id": "tier1", "text": "coming"}),
    ]:
        events = record(
            "/internal/events",
            event_id="trace-event-1",
            patient_id="p1",
            occurred_at="2026-01-01T03:06:00+06:00",
            source=item[0],
            kind=item[1],
            payload=item[2],
        )
        steps.append(
            {"step": "event", "source": item[0], "kind": item[1], "record_id": events["record_id"]}
        )

    level = record(
        "/api/v1/levels",
        patient_id="p1",
        incident_id="trace-incident-1",
        severity="P1",
        rule_set="NIGHT_ABSENCE_P1",
    )
    steps.append({"step": "level", "record_id": level["level_id"], "severity": level["severity"]})

    note = record(
        "/api/v1/referral-notes",
        patient_id="p1",
        incident_id="trace-incident-1",
        intake_id=intake["intake_id"],
        writer="fixed_template",
    )
    steps.append({"step": "referral-note", "record_id": note["note_id"]})

    _ = record(
        f"/api/v1/referral-notes/{note['note_id']}/approve",
        approved_by="simulated-nurse",
    )
    steps.append({"step": "approval", "record_id": note["note_id"], "status": "ok"})

    sent = record(f"/api/v1/referral-notes/{note['note_id']}/send")
    steps.append({"step": "send", "fhir_path": sent["fhir_path"], "clinic": sent["clinic"]})

    bundle = sent["fhir"]
    if bundle.get("resourceType") != "Bundle":
        raise SystemExit("FHIR response is not a Bundle")
    if bundle["entry"][0]["resource"]["resourceType"] != "Composition":
        raise SystemExit("FHIR Bundle first entry is not Composition")
    local_dir = Path("reports/clinic_outbox")
    local_dir.mkdir(parents=True, exist_ok=True)
    local_file = local_dir / f"{note['note_id']}.json"
    local_file.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    steps.append({"step": "fhir-file", "bytes": local_file.stat().st_size, "status": "ok"})

    outcome = record(
        "/api/v1/outcomes",
        patient_id="p1",
        incident_id="trace-incident-1",
        visit_occurred=True,
        follow_up_needed="no",
    )
    steps.append({"step": "outcome", "record_id": outcome["outcome_id"], "status": "ok"})

    trace = {"simulated": True, "steps": steps}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(trace, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
