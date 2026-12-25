"""PostgreSQL persistence for the care pathway service."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import asyncpg

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS care_intakes (
        intake_id UUID PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        name TEXT NOT NULL,
        age_years INTEGER NOT NULL,
        language TEXT NOT NULL,
        dialect TEXT NOT NULL DEFAULT '',
        usual_sleep_time TEXT,
        usual_night_bathroom_trips INTEGER NOT NULL DEFAULT 0,
        walking_aid TEXT NOT NULL DEFAULT '',
        past_falls INTEGER NOT NULL DEFAULT 0,
        hearing_problems BOOLEAN NOT NULL DEFAULT FALSE,
        sight_problems BOOLEAN NOT NULL DEFAULT FALSE,
        conditions_text TEXT NOT NULL DEFAULT '',
        allergies_text TEXT NOT NULL DEFAULT '',
        family_question TEXT NOT NULL DEFAULT '',
        contacts JSONB NOT NULL DEFAULT '[]'::jsonb,
        key_holder TEXT NOT NULL DEFAULT '',
        preferred_clinic TEXT NOT NULL DEFAULT '',
        consent_status TEXT NOT NULL DEFAULT 'ACTIVE',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS care_danger_reports (
        report_id UUID PRIMARY KEY,
        patient_id TEXT NOT NULL,
        answers JSONB NOT NULL,
        result TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS care_levels (
        level_id UUID PRIMARY KEY,
        patient_id TEXT NOT NULL,
        incident_id TEXT,
        severity TEXT NOT NULL,
        rule_set TEXT NOT NULL DEFAULT '',
        recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS referral_notes (
        note_id UUID PRIMARY KEY,
        patient_id TEXT NOT NULL,
        incident_id TEXT,
        intake_id UUID,
        writer TEXT NOT NULL,
        lines JSONB NOT NULL,
        consent_status TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS referral_approvals (
        note_id UUID PRIMARY KEY REFERENCES referral_notes(note_id),
        approved_by TEXT NOT NULL,
        approved_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS care_outcomes (
        outcome_id UUID PRIMARY KEY,
        patient_id TEXT NOT NULL,
        incident_id TEXT,
        visit_occurred BOOLEAN,
        follow_up_needed TEXT NOT NULL DEFAULT '',
        recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS incident_records (
        record_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        occurred_at TIMESTAMPTZ NOT NULL,
        source TEXT NOT NULL,
        kind TEXT NOT NULL,
        payload JSONB NOT NULL DEFAULT '{}'::jsonb,
        recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS incident_records_event_idx ON incident_records (event_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS incident_records_patient_idx
        ON incident_records (patient_id, occurred_at);
    """,
    """
    CREATE TABLE IF NOT EXISTS care_daytime_reports (
        report_id UUID PRIMARY KEY,
        patient_id TEXT NOT NULL,
        transcript_bn TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'PENDING_CONFIRMATION',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    ALTER TABLE care_danger_reports ADD COLUMN IF NOT EXISTS daytime_report_id TEXT;
    """,
    """
    ALTER TABLE care_danger_reports ADD COLUMN IF NOT EXISTS confirmation_status TEXT;
    """,
)


def _now() -> datetime:
    return datetime.now(UTC)

def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_json_safe(val) for val in value]
    return value


def _row(row: asyncpg.Record | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return _json_safe(dict(row))


class CarePathwayStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def ensure_schema(self) -> None:
        async with self.pool.acquire() as conn:
            for statement in _SCHEMA:
                await conn.execute(statement)

    async def create_intake(self, intake: dict[str, Any]) -> dict[str, Any]:
        intake_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO care_intakes (
                    intake_id, tenant_id, patient_id, name, age_years, language, dialect,
                    usual_sleep_time, usual_night_bathroom_trips, walking_aid, past_falls,
                    hearing_problems, sight_problems, conditions_text, allergies_text,
                    family_question, contacts, key_holder, preferred_clinic, consent_status
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20)
                """,
                intake_id,
                intake["tenant_id"],
                intake["patient_id"],
                intake["name"],
                int(intake["age_years"]),
                intake["language"],
                intake.get("dialect", ""),
                intake.get("usual_sleep_time"),
                int(intake.get("usual_night_bathroom_trips", 0)),
                intake.get("walking_aid", ""),
                int(intake.get("past_falls", 0)),
                bool(intake.get("hearing_problems", False)),
                bool(intake.get("sight_problems", False)),
                intake.get("conditions_text", ""),
                intake.get("allergies_text", ""),
                intake.get("family_question", ""),
                json.dumps(intake.get("contacts", []), ensure_ascii=False),
                intake.get("key_holder", ""),
                intake.get("preferred_clinic", ""),
                intake.get("consent_status", "ACTIVE"),
            )
        return {**intake, "intake_id": intake_id, "created_at": _now().isoformat()}

    async def create_danger_report(
        self,
        patient_id: str,
        answers: dict[str, str],
        result: str,
        daytime_report_id: str | None = None,
        confirmation_status: str | None = None,
    ) -> dict[str, Any]:
        report_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO care_danger_reports (
                    report_id, patient_id, answers, result, daytime_report_id, confirmation_status
                )
                VALUES ($1,$2,$3,$4,$5,$6)
                """,
                report_id,
                patient_id,
                json.dumps(answers, ensure_ascii=False),
                result,
                daytime_report_id,
                confirmation_status,
            )
        return {
            "report_id": report_id,
            "patient_id": patient_id,
            "answers": answers,
            "result": result,
            "daytime_report_id": daytime_report_id,
            "confirmation_status": confirmation_status,
        }

    async def create_daytime_report(
        self, patient_id: str, transcript_bn: str, confidence: float
    ) -> dict[str, Any]:
        report_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO care_daytime_reports (report_id, patient_id, transcript_bn, confidence)
                VALUES ($1,$2,$3,$4)
                """,
                report_id,
                patient_id,
                transcript_bn,
                confidence,
            )
        return {
            "report_id": report_id,
            "patient_id": patient_id,
            "transcript_bn": transcript_bn,
            "confidence": confidence,
            "status": "PENDING_CONFIRMATION",
        }

    async def get_daytime_report(self, report_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM care_daytime_reports WHERE report_id = $1", report_id
            )
        return _row(row)

    async def set_daytime_report_status(self, report_id: str, status: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE care_daytime_reports SET status = $1 WHERE report_id = $2",
                status,
                report_id,
            )

    async def create_level(
        self, patient_id: str, severity: str, rule_set: str, incident_id: str | None
    ) -> dict[str, Any]:
        level_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO care_levels (level_id, patient_id, incident_id, severity, rule_set)
                VALUES ($1,$2,$3,$4,$5)
                """,
                level_id,
                patient_id,
                incident_id,
                severity,
                rule_set,
            )
        return {
            "level_id": level_id,
            "patient_id": patient_id,
            "incident_id": incident_id,
            "severity": severity,
            "rule_set": rule_set,
        }

    async def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM safety_incidents WHERE incident_id = $1", incident_id
            )
        return _row(row)

    async def get_intake(self, intake_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM care_intakes WHERE intake_id = $1", intake_id
            )
        if not row:
            return None
        item = _row(row) or {}
        item["contacts"] = item.get("contacts") or []
        return item

    async def list_records(self, patient_id: str) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM incident_records WHERE patient_id = $1 ORDER BY occurred_at ASC",
                patient_id,
            )
        return [_json_safe(dict(row)) for row in rows]

    async def record_event(
        self,
        *,
        event_id: str,
        patient_id: str,
        occurred_at: Any,
        source: str,
        kind: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO incident_records (
                    event_id, patient_id, occurred_at, source, kind, payload
                ) VALUES ($1,$2,$3,$4,$5,$6)
                RETURNING record_id, event_id, patient_id, occurred_at, source, kind, payload
                """,
                event_id,
                patient_id,
                occurred_at,
                source,
                kind,
                json.dumps(payload, ensure_ascii=False),
            )
        return _row(row) or {}

    async def create_referral_note(
        self,
        *,
        patient_id: str,
        incident_id: str | None,
        intake_id: str | None,
        writer: str,
        lines: list[dict[str, Any]],
        consent_status: str,
    ) -> dict[str, Any]:
        note_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO referral_notes (
                    note_id, patient_id, incident_id, intake_id, writer, lines, consent_status
                ) VALUES ($1,$2,$3,$4,$5,$6,$7)
                """,
                note_id,
                patient_id,
                incident_id,
                intake_id,
                writer,
                json.dumps(lines, ensure_ascii=False),
                consent_status,
            )
        return {
            "note_id": note_id,
            "patient_id": patient_id,
            "incident_id": incident_id,
            "intake_id": intake_id,
            "writer": writer,
            "lines": lines,
            "consent_status": consent_status,
        }

    async def get_note(self, note_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM referral_notes WHERE note_id = $1", note_id)
        return _row(row)

    async def approve_note(self, note_id: str, approved_by: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM referral_notes WHERE note_id = $1", note_id)
            if not exists:
                return None
            await conn.execute(
                """
                INSERT INTO referral_approvals (note_id, approved_by)
                VALUES ($1,$2)
                ON CONFLICT (note_id) DO UPDATE SET
                    approved_by = EXCLUDED.approved_by,
                    approved_at = now()
                """,
                note_id,
                approved_by,
            )
            row = await conn.fetchrow(
                "SELECT * FROM referral_approvals WHERE note_id = $1", note_id
            )
        return _row(row)

    async def get_approval(self, note_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM referral_approvals WHERE note_id = $1", note_id
            )
        return _row(row)

    async def latest_level(self, patient_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM care_levels WHERE patient_id = $1 ORDER BY recorded_at DESC LIMIT 1",
                patient_id,
            )
        return _row(row)

    async def due_intakes(self, due_minutes: int) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT i.intake_id, i.patient_id, i.preferred_clinic
                FROM care_intakes i
                WHERE i.created_at < now() - ($1 || ' minutes')::interval
                  AND NOT EXISTS (SELECT 1 FROM care_outcomes o WHERE o.patient_id = i.patient_id)
                ORDER BY i.created_at ASC
                """,
                due_minutes,
            )
        return [_json_safe(dict(row)) for row in rows]

    async def create_outcome(
        self,
        *,
        patient_id: str,
        incident_id: str | None,
        visit_occurred: bool | None,
        follow_up_needed: str,
    ) -> dict[str, Any]:
        outcome_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO care_outcomes (
                    outcome_id, patient_id, incident_id, visit_occurred, follow_up_needed
                ) VALUES ($1,$2,$3,$4,$5)
                """,
                outcome_id,
                patient_id,
                incident_id,
                visit_occurred,
                follow_up_needed,
            )
        return {
            "outcome_id": outcome_id,
            "patient_id": patient_id,
            "incident_id": incident_id,
            "visit_occurred": visit_occurred,
            "follow_up_needed": follow_up_needed,
        }

    async def consent_status(self, patient_id: str) -> str:
        async with self.pool.acquire() as conn:
            return (
                await conn.fetchval(
                    "SELECT consent_status FROM patient_consent WHERE patient_id = $1", patient_id
                )
                or "UNKNOWN"
            )

    async def latest_explanation(
        self, patient_id: str, incident_id: str | None
    ) -> dict[str, Any] | None:
        try:
            async with self.pool.acquire() as conn:
                if incident_id:
                    row = await conn.fetchrow(
                        "SELECT * FROM event_explanations "
                        "WHERE patient_id = $1 AND incident_id = $2 "
                        "ORDER BY created_at DESC LIMIT 1",
                        patient_id,
                        incident_id,
                    )
                else:
                    row = await conn.fetchrow(
                        "SELECT * FROM event_explanations WHERE patient_id = $1 "
                        "ORDER BY created_at DESC LIMIT 1",
                        patient_id,
                    )
        except asyncpg.UndefinedTableError:
            return None
        if row is None:
            return None
        item = _row(row) or {}
        for key in ("lines", "dropped_lines"):
            if isinstance(item.get(key), str):
                item[key] = json.loads(str(item[key]))
        return item
