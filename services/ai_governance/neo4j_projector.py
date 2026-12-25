from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _driver_session(driver: Any) -> Any:
    if driver is None:
        return None
    return driver.session()


class Neo4jProjector:
    """Track-A idempotent replay and Track-B human-confirmed caregiver drafts."""

    def __init__(self) -> None:
        self._memory_drafts: dict[str, dict[str, Any]] = {}

    async def replay_track_a(self, pg_pool: Any, neo4j_driver: Any | None = None) -> dict[str, int]:
        stats = {"patients": 0, "devices": 0, "incidents": 0, "caregiver_tiers": 0}
        if pg_pool is None:
            return stats

        async with pg_pool.acquire() as conn:
            telemetry_rows = await conn.fetch(
                "SELECT DISTINCT patient_id, device_id FROM telemetry_epochs "
                "ORDER BY patient_id, device_id"
            )
            incident_rows = await conn.fetch(
                "SELECT patient_id, incident_id, severity FROM safety_incidents "
                "ORDER BY patient_id, incident_id"
            )
            caregiver_rows = await conn.fetch(
                "SELECT patient_id, tier FROM caregiver_roster ORDER BY patient_id, tier"
            )

        session = _driver_session(neo4j_driver)
        if session is None:
            for _ in telemetry_rows:
                stats["patients"] += 1
                stats["devices"] += 1
            for _ in incident_rows:
                stats["incidents"] += 1
            for _ in caregiver_rows:
                stats["caregiver_tiers"] += 1
            return stats

        with session:
            for row in telemetry_rows:
                patient_id = str(row["patient_id"])
                device_id = str(row["device_id"])
                session.run(
                    """
                    MERGE (p:Patient {patient_id: $patient_id})
                    MERGE (d:Device {device_id: $device_id})
                    MERGE (p)-[r:HAS_DEVICE]->(d)
                    """,
                    patient_id=patient_id,
                    device_id=device_id,
                )
                stats["patients"] += 1
                stats["devices"] += 1
            for row in incident_rows:
                patient_id = str(row["patient_id"])
                incident_id = str(row["incident_id"])
                session.run(
                    """
                    MERGE (p:Patient {patient_id: $patient_id})
                    MERGE (i:Incident {incident_id: $incident_id})
                    SET i.severity = $severity, i.source = event_record
                    MERGE (p)-[r:EXPERIENCED]->(i)
                    """,
                    patient_id=patient_id,
                    incident_id=incident_id,
                    severity=str(row["severity"]),
                )
                stats["incidents"] += 1
            for row in caregiver_rows:
                patient_id = str(row["patient_id"])
                tier = str(row["tier"])
                session.run(
                    """
                    MERGE (p:Patient {patient_id: $patient_id})
                    MERGE (c:CaregiverTier {tier: $tier})
                    MERGE (p)-[r:HAS_RESPONDER]->(c)
                    """,
                    patient_id=patient_id,
                    tier=tier,
                )
                stats["caregiver_tiers"] += 1
        return stats

    def write_track_b_note(
        self,
        neo4j_driver: Any | None,
        patient_id: str,
        text: str,
    ) -> dict[str, Any]:
        note_id = str(uuid.uuid4())
        created_at = _now_iso()
        session = _driver_session(neo4j_driver)
        if session is not None:
            with session:
                session.run(
                    """
                    MERGE (p:Patient {patient_id: $patient_id})
                    CREATE (n:CaregiverDraft {
                        note_id: $note_id,
                        text: $text,
                        confirmed_by_human: false,
                        source: model_suggestion,
                        created_at: $created_at
                    })
                    MERGE (p)-[r:HAS_DRAFT]->(n)
                    """,
                    patient_id=patient_id,
                    note_id=note_id,
                    text=text,
                    created_at=created_at,
                )
        draft = {
            "note_id": note_id,
            "patient_id": patient_id,
            "text": text,
            "confirmed_by_human": False,
            "source": "model_suggestion",
            "created_at": created_at,
        }
        self._memory_drafts[note_id] = dict(draft)
        return draft

    def confirm_track_b_note(
        self,
        neo4j_driver: Any | None,
        note_id: str,
        confirmed_by: str,
    ) -> dict[str, Any]:
        """Only an explicit human confirmation promotes a model-suggestion draft."""
        if not confirmed_by.strip():
            raise ValueError("confirmed_by must name the confirming person")
        draft = self._memory_drafts.get(note_id)
        session = _driver_session(neo4j_driver)
        if draft is None and session is None:
            raise KeyError(note_id)
        confirmed_at = _now_iso()
        if session is not None:
            with session:
                session.run(
                    """
                    MATCH (n:CaregiverDraft {note_id: $note_id})
                    SET n.confirmed_by_human = true,
                        n.confirmed_by = $confirmed_by,
                        n.confirmed_at = $confirmed_at
                    """,
                    note_id=note_id,
                    confirmed_by=confirmed_by,
                    confirmed_at=confirmed_at,
                )
        confirmed = {
            "note_id": note_id,
            "confirmed_by_human": True,
            "confirmed_by": confirmed_by,
            "confirmed_at": confirmed_at,
        }
        if draft is not None:
            draft.update(confirmed)
            return dict(draft)
        return confirmed
