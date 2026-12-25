"""Unit tests for the care pathway intake, triage and referral service."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "care_pathway"))

import httpx  # noqa: E402
import pytest  # noqa: E402

import services.care_pathway.danger as danger  # noqa: E402
import services.care_pathway.main as main  # noqa: E402
import services.care_pathway.note as note  # noqa: E402
from services.care_pathway.fhir_util import build_fhir_bundle  # noqa: E402


class FakeStore:
    def __init__(self) -> None:
        self.intakes: dict[str, dict[str, Any]] = {}
        self.danger_reports: list[dict[str, Any]] = []
        self.levels: list[dict[str, Any]] = []
        self.notes: dict[str, dict[str, Any]] = {}
        self.approvals: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.consent = "ACTIVE"
        self.follow_ups: list[dict[str, Any]] = []
        self.pool = None
        self.explanation: dict[str, Any] | None = None
        self.daytime_reports: dict[str, dict[str, Any]] = {}

    async def ensure_schema(self) -> None:
        return None

    async def create_intake(self, intake: dict[str, Any]) -> dict[str, Any]:
        record = {**intake, "intake_id": "intake-1"}
        self.intakes[record["intake_id"]] = record
        return record

    async def create_danger_report(
        self,
        patient_id: str,
        answers: dict[str, str],
        result: str,
        daytime_report_id: str | None = None,
        confirmation_status: str | None = None,
    ) -> dict[str, Any]:
        record = {
            "report_id": "report-1",
            "patient_id": patient_id,
            "answers": answers,
            "result": result,
            "daytime_report_id": daytime_report_id,
            "confirmation_status": confirmation_status,
        }
        self.danger_reports.append(record)
        return record

    async def create_daytime_report(
        self, patient_id: str, transcript_bn: str, confidence: float
    ) -> dict[str, Any]:
        record = {
            "report_id": f"daytime-{len(self.daytime_reports) + 1}",
            "patient_id": patient_id,
            "transcript_bn": transcript_bn,
            "confidence": confidence,
            "status": "PENDING_CONFIRMATION",
        }
        self.daytime_reports[record["report_id"]] = record
        return record

    async def get_daytime_report(self, report_id: str) -> dict[str, Any] | None:
        return self.daytime_reports.get(report_id)

    async def set_daytime_report_status(self, report_id: str, status: str) -> None:
        if report_id in self.daytime_reports:
            self.daytime_reports[report_id]["status"] = status

    async def create_level(
        self, patient_id: str, severity: str, rule_set: str, incident_id: str | None
    ) -> dict[str, Any]:
        record = {
            "level_id": "level-1",
            "patient_id": patient_id,
            "incident_id": incident_id,
            "severity": severity,
            "rule_set": rule_set,
        }
        self.levels.append(record)
        return record

    async def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        for item in self.levels:
            if item["incident_id"] == incident_id:
                return {"incident_id": incident_id, "severity": item["severity"]}
        return None

    async def get_intake(self, intake_id: str) -> dict[str, Any] | None:
        return self.intakes.get(intake_id)

    async def list_records(self, patient_id: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e.get("patient_id") == patient_id]

    async def list_events(self, patient_id: str) -> list[dict[str, Any]]:
        return self.list_records(patient_id)

    async def latest_level(self, patient_id: str) -> dict[str, Any] | None:
        return self.levels[-1] if self.levels else None

    async def record_event(self, **kwargs: Any) -> dict[str, Any]:
        event = {"ledger_id": 1, **kwargs}
        self.events.append(event)
        return event

    async def create_referral_note(self, **kwargs: Any) -> dict[str, Any]:
        record = {"note_id": "note-1", **kwargs}
        self.notes[record["note_id"]] = record
        return record

    async def get_note(self, note_id: str) -> dict[str, Any] | None:
        return self.notes.get(note_id)

    async def approve_note(self, note_id: str, approved_by: str) -> dict[str, Any] | None:
        if note_id not in self.notes:
            return None
        approval = {
            "note_id": note_id,
            "approved_by": approved_by,
            "approved_at": datetime.now(UTC),
        }
        self.approvals[note_id] = approval
        return approval

    async def get_approval(self, note_id: str) -> dict[str, Any] | None:
        return self.approvals.get(note_id)

    async def consent_status(self, patient_id: str) -> str:
        return self.consent

    async def latest_explanation(
        self, patient_id: str, incident_id: str | None
    ) -> dict[str, Any] | None:
        return self.explanation

    async def create_outcome(self, **kwargs: Any) -> dict[str, Any]:
        record = {"outcome_id": "outcome-1", **kwargs}
        self.follow_ups.append(record)
        return record

    async def due_intakes(self, due_minutes: int) -> list[dict[str, Any]]:
        return [
            {"intake_id": "intake-1", "patient_id": "p1", "preferred_clinic": "local-test-clinic"}
        ]


@pytest.fixture
def fake_store(monkeypatch: pytest.MonkeyPatch) -> FakeStore:
    fakes = FakeStore()
    monkeypatch.setattr(main, "store", fakes)
    return fakes


@pytest.fixture
async def client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


def test_danger_signs_yes_no_not_sure() -> None:
    all_no = {sign.key: "no" for sign in danger.DANGER_SIGNS}
    result, _ = danger.evaluate_danger_signs(all_no)
    assert result == danger.OFFER_CLINIC
    for sign in danger.DANGER_SIGNS:
        result, _ = danger.evaluate_danger_signs({**all_no, sign.key: "yes"})
        assert result == danger.CALL_999
        result, _ = danger.evaluate_danger_signs({**all_no, sign.key: "not sure"})
        assert result == danger.CALL_999
    result, _ = danger.evaluate_danger_signs({})
    assert result == danger.CALL_999


async def test_referral_note_includes_event_account(
    client: httpx.AsyncClient, fake_store: FakeStore
) -> None:
    fake_store.explanation = {
        "explanation_id": "expl-1",
        "incident_id": "inc-1",
        "patient_id": "p1",
        "writer": "fixed_template",
        "narrative_en": "Event account from the records.",
        "narrative_bn": "রেকর্ড থেকে ঘটনার বিবরণ।",
        "lines": [
            {
                "time": "2026-01-01T03:00:00+00:00",
                "text_en": "Emergency alert sent to the family",
                "text_bn": "পরিবারকে জরুরি সতর্কবার্তা পাঠানো হয়েছে",
                "evidence": "Observed",
                "source": "timer",
                "record_id": "103",
            }
        ],
    }
    response = await client.post(
        "/api/v1/referral-notes",
        json={"patient_id": "p1", "incident_id": "inc-1", "writer": "fixed_template"},
    )
    assert response.status_code == 200
    lines = response.json()["lines"]
    account = [item for item in lines if "Event account" in str(item.get("text_en", ""))]
    assert account and account[0]["record_id"] == "expl-1"
    assert any("ঘটনার বিবরণ" in str(item.get("text_bn", "")) for item in lines)
    assert any(
        item.get("fact_type") == "OBSERVED" and item.get("record_id") == "103"
        for item in lines
    )


async def test_danger_report_disclaimer(client: httpx.AsyncClient, fake_store: FakeStore) -> None:
    response = await client.get("/api/v1/danger-signs")
    assert response.status_code == 200
    assert response.json()["disclaimer"] == danger.DISCLAIMER
    response = await client.post(
        "/api/v1/danger-signs",
        json={"patient_id": "p1", "answers": {"chest_pain": "yes"}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["result"] == danger.CALL_999
    assert body["disclaimer"] == danger.DISCLAIMER


async def test_note_cannot_send_without_approval(
    client: httpx.AsyncClient, fake_store: FakeStore
) -> None:
    fake_store.notes["note-1"] = {
        "note_id": "note-1",
        "patient_id": "p1",
        "intake_id": None,
        "writer": "fixed_template",
        "lines": "[]",
        "consent_status": "ACTIVE",
    }
    response = await client.post("/api/v1/referral-notes/note-1/send")
    assert response.status_code == 409
    assert "not been approved" in response.json()["detail"]


async def test_note_cannot_send_with_revoked_consent(
    client: httpx.AsyncClient,
    fake_store: FakeStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main.settings, "clinic_outbox_dir", tmp_path)
    fake_store.consent = "REVOKED"
    fake_store.notes["note-1"] = {
        "note_id": "note-1",
        "patient_id": "p1",
        "intake_id": None,
        "writer": "fixed_template",
        "lines": "[]",
        "consent_status": "REVOKED",
    }
    fake_store.approvals["note-1"] = {
        "note_id": "note-1",
        "approved_by": "nurse",
        "approved_at": datetime.now(UTC),
    }
    response = await client.post("/api/v1/referral-notes/note-1/send")
    assert response.status_code == 409
    assert "revoked" in response.json()["detail"]


async def test_note_cannot_send_to_unapproved_clinic(
    client: httpx.AsyncClient,
    fake_store: FakeStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main.settings, "clinic_outbox_dir", tmp_path)
    fake_store.consent = "ACTIVE"
    fake_store.intakes["intake-1"] = {
        "intake_id": "intake-1",
        "patient_id": "p1",
        "name": "Test Person",
        "preferred_clinic": "other-clinic",
    }
    fake_store.notes["note-1"] = {
        "note_id": "note-1",
        "patient_id": "p1",
        "intake_id": "intake-1",
        "writer": "fixed_template",
        "lines": "[]",
        "consent_status": "ACTIVE",
    }
    fake_store.approvals["note-1"] = {
        "note_id": "note-1",
        "approved_by": "nurse",
        "approved_at": datetime.now(UTC),
    }
    response = await client.post("/api/v1/referral-notes/note-1/send")
    assert response.status_code == 409
    assert "not approved" in response.json()["detail"]


def test_note_lines_carry_record_ids() -> None:
    intake = {
        "intake_id": "intake-1",
        "name": "Test Person",
        "age_years": 80,
        "language": "bn",
        "contacts": [{"name": "Family", "phone": "+8801000000001"}],
        "conditions_text": "",
        "allergies_text": "",
        "family_question": "",
    }
    incident = {"incident_id": "inc-1", "severity": "P1", "created_at": "2026-01-01T00:00:00+06:00"}
    records = [
        {
            "record_id": 10,
            "kind": "answer",
            "source": "bed",
            "occurred_at": "03:06",
            "payload": {"response_intent": "FINE"},
        }
    ]
    lines = note.build_referral_lines(intake=intake, incident=incident, records=records, level=None)
    assert any(item["fact_type"] == "OBSERVED" for item in lines)
    assert all(item["record_id"] for item in lines if item["fact_type"] == "OBSERVED")
    assert any(item["fact_type"] == "NOT_KNOWN" for item in lines)


def test_drop_unrecorded_observed() -> None:
    lines = [
        {"record_id": None, "fact_type": "OBSERVED", "text_en": "bad", "text_bn": "bad"},
        {"record_id": None, "fact_type": "NOT_KNOWN", "text_en": "unknown", "text_bn": "unknown"},
    ]
    kept = note.drop_unrecorded_observed(lines)
    assert len(kept) == 1
    assert kept[0]["fact_type"] == "NOT_KNOWN"


def test_fhir_bundle_validates() -> None:
    bundle = build_fhir_bundle(
        note_id="note-1",
        patient_id="p1",
        patient_name="Test Person",
        approved_by="nurse",
        approved_at=datetime.now(UTC),
        incident={"severity": "P1"},
        referral_text="fall",
    )
    assert bundle["resourceType"] == "Bundle"
    assert bundle["entry"][0]["resource"]["resourceType"] == "Composition"
