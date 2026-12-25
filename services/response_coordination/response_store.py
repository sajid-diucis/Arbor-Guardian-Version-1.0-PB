from __future__ import annotations

import json
import uuid
from typing import Any

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS response_incidents (
        event_id TEXT PRIMARY KEY,
        incident_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        patient_id TEXT NOT NULL,
        severity TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'OPEN',
        closed_by TEXT,
        closed_at TIMESTAMPTZ,
        next_contact_index INTEGER NOT NULL DEFAULT 0,
        account_shared BOOLEAN NOT NULL DEFAULT FALSE,
        ack_status TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS response_replies (
        reply_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id TEXT NOT NULL,
        sender TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL DEFAULT 'contact',
        text TEXT NOT NULL,
        intent TEXT NOT NULL,
        processed BOOLEAN NOT NULL DEFAULT FALSE,
        received_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS response_actions (
        action_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id TEXT NOT NULL,
        action TEXT NOT NULL,
        dedup_key TEXT NOT NULL UNIQUE,
        detail JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS response_approved_contacts (
        patient_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        number TEXT NOT NULL,
        channel TEXT NOT NULL DEFAULT 'voice',
        approved BOOLEAN NOT NULL DEFAULT TRUE,
        PRIMARY KEY (patient_id, position)
    );
    """,
)


def _row(record: Any) -> dict[str, Any]:
    return dict(record)


class ResponseStore:
    """PostgreSQL is the source of truth so coordination resumes after restart."""

    def __init__(self, pool: Any) -> None:
        self.pool = pool

    async def ensure_schema(self) -> None:
        async with self.pool.acquire() as conn:
            for statement in _SCHEMA:
                await conn.execute(statement)

    async def open_incident(
        self, event_id: str, tenant_id: str, patient_id: str, severity: str
    ) -> dict[str, Any]:
        """Repeated events open exactly one incident (event_id is the dedup key)."""
        incident_id = uuid.uuid4().hex
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO response_incidents
                    (event_id, incident_id, tenant_id, patient_id, severity)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (event_id) DO NOTHING
                """,
                event_id,
                incident_id,
                tenant_id,
                patient_id,
                severity,
            )
            row = await conn.fetchrow(
                "SELECT * FROM response_incidents WHERE event_id = $1", event_id
            )
        return _row(row)

    async def get_incident(self, event_id: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM response_incidents WHERE event_id = $1", event_id
            )
        return _row(row) if row is not None else None

    async def open_incidents(self) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM response_incidents WHERE status = 'OPEN' ORDER BY created_at"
            )
        return [_row(row) for row in rows]

    async def add_reply(
        self, event_id: str, sender: str, role: str, text: str, intent: str
    ) -> dict[str, Any]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO response_replies (event_id, sender, role, text, intent)
                VALUES ($1, $2, $3, $4, $5) RETURNING *
                """,
                event_id,
                sender,
                role,
                text,
                intent,
            )
        return _row(row)

    async def pending_replies(self, event_id: str) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM response_replies WHERE event_id = $1 AND processed = FALSE "
                "ORDER BY reply_id",
                event_id,
            )
        return [_row(row) for row in rows]

    async def mark_reply_processed(self, reply_id: int) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE response_replies SET processed = TRUE WHERE reply_id = $1", reply_id
            )

    async def record_action(
        self, event_id: str, action: str, dedup_key: str, detail: dict[str, Any]
    ) -> bool:
        """Return True only the first time; the UNIQUE dedup_key makes repeats once-only."""
        async with self.pool.acquire() as conn:
            result = await conn.execute(
                """
                INSERT INTO response_actions (event_id, action, dedup_key, detail)
                VALUES ($1, $2, $3, $4::jsonb)
                ON CONFLICT (dedup_key) DO NOTHING
                """,
                event_id,
                action,
                dedup_key,
                json.dumps(detail, ensure_ascii=False, default=str),
            )
        return result.endswith(" 1")

    async def actions(self, event_id: str) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM response_actions WHERE event_id = $1 ORDER BY action_id",
                event_id,
            )
        items = [_row(row) for row in rows]
        for item in items:
            if isinstance(item["detail"], str):
                item["detail"] = json.loads(item["detail"])
        return items

    async def approved_contacts(self, patient_id: str) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM response_approved_contacts "
                "WHERE patient_id = $1 AND approved = TRUE ORDER BY position",
                patient_id,
            )
        return [_row(row) for row in rows]

    async def advance_contact_index(self, event_id: str, index: int) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE response_incidents SET next_contact_index = $2, updated_at = now() "
                "WHERE event_id = $1",
                event_id,
                index,
            )

    async def mark_account_shared(self, event_id: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE response_incidents SET account_shared = TRUE, updated_at = now() "
                "WHERE event_id = $1",
                event_id,
            )

    async def set_ack_status(self, event_id: str, ack_status: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE response_incidents SET ack_status = $2, updated_at = now() "
                "WHERE event_id = $1",
                event_id,
                ack_status,
            )

    async def close_incident(self, event_id: str, closed_by: str) -> dict[str, Any] | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "UPDATE response_incidents SET status = 'CLOSED', closed_by = $2, "
                "closed_at = now(), updated_at = now() "
                "WHERE event_id = $1 AND status = 'OPEN' RETURNING *",
                event_id,
                closed_by,
            )
        return _row(row) if row is not None else None
