"""PostgreSQL persistence for the event explanation service."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import asyncpg

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS event_explanations (
        explanation_id UUID PRIMARY KEY,
        incident_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        window_start TIMESTAMPTZ NOT NULL,
        window_end TIMESTAMPTZ NOT NULL,
        writer TEXT NOT NULL,
        model_id TEXT NOT NULL,
        template_fallback BOOLEAN NOT NULL DEFAULT TRUE,
        template_fallback_reason TEXT NOT NULL DEFAULT '',
        narrative_en TEXT NOT NULL,
        narrative_bn TEXT NOT NULL,
        lines JSONB NOT NULL,
        dropped_lines JSONB NOT NULL DEFAULT '[]'::jsonb,
        consent_status TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS event_explanations_incident_idx
        ON event_explanations (incident_id, created_at);
    """,
)


def json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: json_safe(val) for key, val in value.items()}
    if isinstance(value, list):
        return [json_safe(val) for val in value]
    return value


class EventExplanationStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def ensure_schema(self) -> None:
        async with self.pool.acquire() as conn:
            for statement in _SCHEMA:
                await conn.execute(statement)

    async def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM safety_incidents WHERE incident_id = $1", incident_id
            )
        return json_safe(dict(row)) if row is not None else None

    async def alert_record_exists(self, event_id: str, patient_id: str) -> bool:
        async with self.pool.acquire() as conn:
            value = await conn.fetchval(
                "SELECT 1 FROM incident_records "
                "WHERE patient_id = $1 AND event_id = $2 AND kind IN ('alert', 'contact') "
                "LIMIT 1",
                patient_id,
                event_id,
            )
        return value is not None

    async def fetch_records(
        self, patient_id: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM incident_records "
                "WHERE patient_id = $1 AND occurred_at >= $2 AND occurred_at <= $3 "
                "ORDER BY occurred_at ASC",
                patient_id,
                start,
                end,
            )
        return [json_safe(dict(row)) for row in rows]

    async def insert_explanation(
        self,
        *,
        incident_id: str,
        patient_id: str,
        window_start: datetime,
        window_end: datetime,
        writer: str,
        model_id: str,
        template_fallback: bool,
        template_fallback_reason: str,
        narrative_en: str,
        narrative_bn: str,
        lines: list[dict[str, Any]],
        dropped_lines: list[dict[str, Any]],
        consent_status: str,
    ) -> dict[str, Any]:
        explanation_id = str(uuid.uuid4())
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO event_explanations (
                    explanation_id, incident_id, patient_id, window_start, window_end,
                    writer, model_id, template_fallback, template_fallback_reason,
                    narrative_en, narrative_bn, lines, dropped_lines, consent_status
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
                """,
                explanation_id,
                incident_id,
                patient_id,
                window_start,
                window_end,
                writer,
                model_id,
                template_fallback,
                template_fallback_reason,
                narrative_en,
                narrative_bn,
                json.dumps(lines, ensure_ascii=False),
                json.dumps(dropped_lines, ensure_ascii=False),
                consent_status,
            )
        return {
            "explanation_id": explanation_id,
            "incident_id": incident_id,
            "patient_id": patient_id,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "writer": writer,
            "model_id": model_id,
            "template_fallback": template_fallback,
            "template_fallback_reason": template_fallback_reason,
            "narrative_en": narrative_en,
            "narrative_bn": narrative_bn,
            "lines": lines,
            "dropped_lines": dropped_lines,
            "consent_status": consent_status,
            "created_at": datetime.now(UTC).isoformat(),
        }

    async def get_explanation(self, explanation_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM event_explanations WHERE explanation_id = $1",
                explanation_id,
            )
        if row is None:
            return None
        item: dict[str, Any] = json_safe(dict(row))
        for key in ("lines", "dropped_lines"):
            if isinstance(item.get(key), str):
                item[key] = json.loads(str(item[key]))
        return item
