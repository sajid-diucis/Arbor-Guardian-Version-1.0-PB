"""Unit tests for the event explanation agent and the incident evidence MCP server."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "event_explanation"))

import explanation_agent as agent  # noqa: E402
import httpx  # noqa: E402
import incident_evidence_mcp as evidence  # noqa: E402
import pytest  # noqa: E402
from explanation_audit import WormAuditLog  # noqa: E402

from services.care_pathway.note import (  # noqa: E402
    drop_unrecorded_observed,
    explanation_note_lines,
)

ALERT_TIME = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
INCIDENT = {
    "incident_id": "inc-1",
    "event_id": "evt-1",
    "patient_id": "p1",
    "severity": "P1",
    "cloud_dispatched": True,
    "offline_dispatched": False,
    "created_at": ALERT_TIME.isoformat(),
}


def _record(
    record_id: str, kind: str, source: str, offset_min: int, patient: str = "p1"
) -> dict[str, Any]:
    return {
        "record_id": record_id,
        "event_id": "evt-1",
        "patient_id": patient,
        "kind": kind,
        "source": source,
        "occurred_at": (ALERT_TIME + timedelta(minutes=offset_min)).isoformat(),
        "payload": {},
    }


RECORDS = [
    _record("103", "alert", "timer", 0),
    _record("101", "left_bed", "bed", -25),
    _record("105", "reply", "reply", 5),
    _record("102", "P2_CHECK", "timer", -10),
    _record("104", "contact", "cloud", 2),
    _record("100", "left_bed", "bed", -120),
    _record("999", "left_bed", "bed", -5, patient="p2"),
]


class FakeStore:
    def __init__(self) -> None:
        self.published: list[dict[str, Any]] = []
        self.alert_exists = False
        self.incident: dict[str, Any] | None = dict(INCIDENT)

    async def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        if self.incident and self.incident["incident_id"] == incident_id:
            return self.incident
        return None

    async def alert_record_exists(self, event_id: str, patient_id: str) -> bool:
        return self.alert_exists

    async def fetch_records(
        self, patient_id: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        return [
            record
            for record in RECORDS
            if record["patient_id"] == patient_id
            and start <= agent.parse_ts(record["occurred_at"]) <= end
        ]

    async def insert_explanation(self, **kwargs: Any) -> dict[str, Any]:
        record = {"explanation_id": "expl-1", **kwargs}
        self.published.append(record)
        return record


class FakeConsent:
    def __init__(self, status: str = "ACTIVE") -> None:
        self.value = status

    async def status(self, patient_id: str) -> str:
        return self.value


class FakeAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def append(self, entry: dict[str, Any]) -> str:
        self.entries.append(entry)
        return "hash"


async def _run(
    store: FakeStore, consent: FakeConsent, audit: FakeAudit, **kwargs: Any
) -> dict[str, Any]:
    return await agent.run_event_explanation(
        "inc-1", store=store, consent=consent, audit=audit, **kwargs
    )


async def test_publishes_ordered_bilingual_lines_with_record_ids() -> None:
    store, consent, audit = FakeStore(), FakeConsent(), FakeAudit()
    result = await _run(store, consent, audit)
    assert result["status"] == "published"
    assert result["writer"] == "fixed_template"
    assert result["template_fallback"] is True
    assert "MedGemma endpoint" in result["template_fallback_reason"]
    lines = result["lines"]
    assert lines
    times = [item["time"] for item in lines]
    assert times == sorted(times)
    known_ids = {"101", "102", "103", "104", "105"}
    for item in lines:
        assert item["record_id"] in known_ids
        assert item["text_en"] and item["text_bn"]
        assert item["evidence"] in {"Observed", "Inferred", "Unknown"}
        assert item["time"] and item["source"]
    assert any(item["evidence"] == "Unknown" for item in lines)
    assert any(item["evidence"] == "Inferred" for item in lines)
    observed_ids = {item["record_id"] for item in lines if item["evidence"] == "Observed"}
    assert observed_ids == known_ids
    assert result["narrative_en"] and result["narrative_bn"]
    assert store.published and audit.entries
    assert audit.entries[0]["action"] == "event_explanation_published"


def test_gaps_are_marked_unknown_with_anchor_records() -> None:
    window_start = ALERT_TIME - timedelta(minutes=60)
    window_end = ALERT_TIME + timedelta(minutes=30)
    records = [record for record in RECORDS if record["patient_id"] == "p1"]
    in_window = [
        record
        for record in records
        if window_start <= agent.parse_ts(record["occurred_at"]) <= window_end
    ]
    lines = agent.build_lines(in_window, window_start, window_end)
    gaps = [item for item in lines if item["evidence"] == "Unknown"]
    assert len(gaps) == 3
    assert gaps[0]["record_id"] == "101"
    assert gaps[1]["record_id"] == "101"
    assert gaps[2]["record_id"] == "105"
    assert all("অজানা" in item["text_bn"] for item in gaps)


def test_verify_drops_lines_without_valid_record_id() -> None:
    records = [{"record_id": "101"}]
    good = {
        "time": ALERT_TIME.isoformat(),
        "text_en": "Left the bed",
        "text_bn": "বিছানা ছেড়েছেন",
        "evidence": "Observed",
        "source": "bed",
        "record_id": "101",
    }
    bad_lines = [
        {**good, "record_id": ""},
        {**good, "record_id": "9999"},
        {**good, "time": ""},
        {**good, "text_en": "Possible diagnosis of disease"},
        {**good, "text_bn": ""},
        {**good, "evidence": "Guessed"},
        {**good, "source": ""},
    ]
    kept, dropped = agent.verify_lines([good, *bad_lines], records)
    assert kept == [good]
    assert len(dropped) == len(bad_lines)
    assert dropped[0]["reasons"] == ["missing_record_id"]
    assert dropped[1]["reasons"] == ["unverified_record_id"]


@pytest.mark.parametrize("status", ["REVOKED", "UNKNOWN", "PROFILING_OPT_OUT"])
async def test_non_active_consent_blocks_publication(status: str) -> None:
    store, audit = FakeStore(), FakeAudit()
    result = await _run(store, FakeConsent(status), audit)
    assert result["status"] == "blocked"
    assert result["block_reason"] == f"consent_{status.lower()}"
    assert not store.published
    assert not audit.entries


async def test_agent_waits_until_the_alert_is_sent() -> None:
    store, consent, audit = FakeStore(), FakeConsent(), FakeAudit()
    assert store.incident is not None
    store.incident["cloud_dispatched"] = False
    result = await _run(store, consent, audit)
    assert result["status"] == "blocked"
    assert result["block_reason"] == "alert_not_sent"
    assert not store.published
    store.alert_exists = True
    result = await _run(store, consent, audit)
    assert result["status"] == "published"


async def test_missing_incident_blocks() -> None:
    store, consent, audit = FakeStore(), FakeConsent(), FakeAudit()
    store.incident = None
    result = await _run(store, consent, audit)
    assert result["block_reason"] == "incident_not_found"
    assert not store.published


class FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        content = json.dumps(
            {"narrative_en": "Account from records.", "narrative_bn": "রেকর্ড থেকে বিবরণ।"}
        )
        return {"choices": [{"message": {"content": content}}]}


class FakeAsyncClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> FakeAsyncClient:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    async def post(self, *args: Any, **kwargs: Any) -> FakeResponse:
        return FakeResponse()


class FailingAsyncClient(FakeAsyncClient):
    async def post(self, *args: Any, **kwargs: Any) -> FakeResponse:
        raise httpx.ConnectError("endpoint down")


async def test_medgemma_writer_used_when_endpoint_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent.httpx, "AsyncClient", FakeAsyncClient)
    store, consent, audit = FakeStore(), FakeConsent(), FakeAudit()
    result = await _run(
        store, consent, audit, medgemma_base_url="http://medgemma:8000"
    )
    assert result["status"] == "published"
    assert result["writer"] == "medgemma"
    assert result["template_fallback"] is False
    assert result["narrative_en"] == "Account from records."


async def test_medgemma_failure_falls_back_and_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent.httpx, "AsyncClient", FailingAsyncClient)
    store, consent, audit = FakeStore(), FakeConsent(), FakeAudit()
    result = await _run(
        store, consent, audit, medgemma_base_url="http://medgemma:8000"
    )
    assert result["status"] == "published"
    assert result["writer"] == "fixed_template"
    assert result["template_fallback"] is True
    assert "failed" in result["template_fallback_reason"]


async def test_no_records_publishes_unknown_account() -> None:
    store, consent, audit = FakeStore(), FakeConsent(), FakeAudit()

    async def empty_records(
        patient_id: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        return []

    store.fetch_records = empty_records  # type: ignore[method-assign]
    result = await _run(store, consent, audit)
    assert result["status"] == "published"
    assert result["lines"] == []
    assert "Unknown" in result["narrative_en"]
    assert "অজানা" in result["narrative_bn"]


class FakeTransaction:
    async def __aenter__(self) -> FakeTransaction:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False


class FakeConn:
    def __init__(self) -> None:
        self.readonly_flags: list[bool] = []
        self.statements: list[str] = []
        self.args: list[tuple[Any, ...]] = []
        self.incident_row: dict[str, Any] | None = {"created_at": ALERT_TIME}
        self.record_rows: list[dict[str, Any]] = [
            {
                "record_id": 101,
                "event_id": "evt-1",
                "occurred_at": ALERT_TIME - timedelta(minutes=25),
                "source": "bed",
                "kind": "left_bed",
                "payload": "{}",
            }
        ]
        self.baseline_row: dict[str, Any] | None = {
            "intake_id": "intake-1",
            "usual_sleep_time": "22:00",
            "usual_night_bathroom_trips": 1,
        }

    def transaction(self, readonly: bool = False) -> FakeTransaction:
        self.readonly_flags.append(readonly)
        return FakeTransaction()

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        self.statements.append(query)
        self.args.append(args)
        if "safety_incidents" in query:
            return self.incident_row
        return self.baseline_row

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.statements.append(query)
        self.args.append(args)
        return self.record_rows


class FakeAcquire:
    def __init__(self, conn: FakeConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> FakeConn:
        return self.conn

    async def __aexit__(self, *args: Any) -> bool:
        return False


class FakePool:
    def __init__(self, conn: FakeConn) -> None:
        self.conn = conn

    def acquire(self) -> FakeAcquire:
        return FakeAcquire(self.conn)


async def test_mcp_is_read_only_person_fixed_and_audited() -> None:
    conn = FakeConn()
    audit = FakeAudit()
    ctx = evidence.IncidentEvidenceContext(
        pool=FakePool(conn), person_id="p1", audit=audit
    )
    timeline = await evidence.incident_timeline(ctx, "inc-1")
    assert timeline["person_id"] == "p1"
    assert timeline["found"] is True
    assert timeline["records"][0]["record_id"] == 101
    assert timeline["records"][0]["payload"] == {}
    baseline = await evidence.personal_baseline(ctx)
    assert baseline["person_id"] == "p1"
    assert baseline["baseline"]["usual_sleep_time"] == "22:00"
    assert conn.readonly_flags == [True, True]
    assert all(query.lstrip().upper().startswith("SELECT") for query in conn.statements)
    assert all("p1" in args for args in conn.args)
    assert [entry["tool"] for entry in audit.entries] == [
        "get_incident_timeline",
        "get_personal_baseline",
    ]
    assert all(entry["read_only"] is True for entry in audit.entries)
    assert all(entry["person_id"] == "p1" for entry in audit.entries)


async def test_mcp_tools_never_accept_a_person_parameter() -> None:
    ctx = evidence.IncidentEvidenceContext(pool=None, person_id="p1", audit=FakeAudit())
    mcp = evidence.create_incident_evidence_mcp(ctx)
    tools = await mcp.list_tools()
    names = sorted(tool.name for tool in tools)
    assert names == [
        "get_incident_timeline",
        "get_personal_baseline",
        "search_confirmed_notes",
    ]
    for tool in tools:
        properties = tool.inputSchema.get("properties", {})
        assert "patient_id" not in properties
        assert "person_id" not in properties


async def test_referral_note_gets_the_account_lines() -> None:
    store, consent, audit = FakeStore(), FakeConsent(), FakeAudit()
    result = await _run(store, consent, audit)
    note_lines = explanation_note_lines(result["explanation"])
    assert note_lines
    assert all(item["record_id"] for item in note_lines)
    assert "Event account" in note_lines[0]["text_en"]
    assert "ঘটনার বিবরণ" in note_lines[0]["text_bn"]
    assert drop_unrecorded_observed(note_lines) == note_lines
    assert explanation_note_lines(None) == []


def test_audit_log_chain_verifies(tmp_path: Path) -> None:
    audit = WormAuditLog(tmp_path / "audit.jsonl")
    audit.append({"tool": "get_incident_timeline", "person_id": "p1"})
    audit.append({"tool": "get_personal_baseline", "person_id": "p1"})
    assert audit.verify_chain()
