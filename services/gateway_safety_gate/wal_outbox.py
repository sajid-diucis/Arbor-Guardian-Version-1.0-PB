from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS gateway_outbox (
    incident_id TEXT PRIMARY KEY,
    event_id TEXT UNIQUE,
    severity TEXT,
    policy_hash TEXT,
    payload_json TEXT,
    ecdsa_sig_b64 TEXT,
    cloud_acked INTEGER DEFAULT 0,
    offline_dispatched INTEGER DEFAULT 0,
    offline_dispatch_ts TEXT,
    ack_status TEXT,
    synced_to_cloud INTEGER DEFAULT 0,
    created_at TEXT
);
"""


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class WalOutbox:
    """Durable SQLite WAL outbox; write commits strictly precede external I/O."""

    def __init__(self, db_path: str | Path) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self._configure()

    def _configure(self) -> None:
        cursor = self.conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=FULL;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.execute(_SCHEMA)
        self.conn.commit()

    def insert(
        self,
        *,
        incident_id: str,
        event_id: str,
        severity: str,
        policy_hash: str,
        payload_json: str,
        ecdsa_sig_b64: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO gateway_outbox
                (incident_id, event_id, severity, policy_hash, payload_json,
                 ecdsa_sig_b64, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                incident_id,
                event_id,
                severity,
                policy_hash,
                payload_json,
                ecdsa_sig_b64,
                utcnow_iso(),
            ),
        )
        self.conn.commit()

    def get(self, incident_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM gateway_outbox WHERE incident_id = ?", (incident_id,)
        ).fetchone()
        return dict(row) if row else None

    def insert_or_update(
        self,
        *,
        incident_id: str,
        event_id: str,
        severity: str,
        policy_hash: str,
        payload_json: str,
        ecdsa_sig_b64: str,
    ) -> None:
        """Insert a new episode, or refresh severity for a retry of the same event_id."""
        self.conn.execute(
            """
            INSERT INTO gateway_outbox
                (incident_id, event_id, severity, policy_hash, payload_json,
                 ecdsa_sig_b64, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
                event_id = excluded.event_id,
                severity = excluded.severity,
                policy_hash = excluded.policy_hash,
                payload_json = excluded.payload_json,
                ecdsa_sig_b64 = excluded.ecdsa_sig_b64
            """,
            (
                incident_id,
                event_id,
                severity,
                policy_hash,
                payload_json,
                ecdsa_sig_b64,
                utcnow_iso(),
            ),
        )
        self.conn.commit()

    def mark_cloud_acked(self, incident_id: str) -> None:
        self.conn.execute(
            """
            UPDATE gateway_outbox
               SET cloud_acked = 1, synced_to_cloud = 1, ack_status = 'CLOUD_202'
             WHERE incident_id = ?
            """,
            (incident_id,),
        )
        self.conn.commit()

    def mark_offline_dispatched(self, incident_id: str, now: str | None = None) -> None:
        self.conn.execute(
            """
            UPDATE gateway_outbox
               SET offline_dispatched = 1, offline_dispatch_ts = ?
             WHERE incident_id = ?
            """,
            (now or utcnow_iso(), incident_id),
        )
        self.conn.commit()

    def mark_synced(self, incident_id: str) -> None:
        self.conn.execute(
            "UPDATE gateway_outbox SET synced_to_cloud = 1 WHERE incident_id = ?",
            (incident_id,),
        )
        self.conn.commit()

    def mark_ack_status(self, incident_id: str, status: str) -> None:
        self.conn.execute(
            "UPDATE gateway_outbox SET ack_status = ? WHERE incident_id = ?",
            (status, incident_id),
        )
        self.conn.commit()

    def list_unsynced(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM gateway_outbox WHERE synced_to_cloud = 0"
        ).fetchall()
        return [dict(row) for row in rows]

    def list_pending_gsm(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT * FROM gateway_outbox
             WHERE offline_dispatched = 1
               AND (ack_status IS NULL OR ack_status != 'ACK_SMS_1')
            """
        ).fetchall()
        return [dict(row) for row in rows]
