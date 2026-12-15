from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _driver_session(driver: Any) -> Any:
    if driver is None:
        return None
    return driver.session()


class Neo4jProjector:
    """Track-A idempotent replay and Track-B human-confirmed caregiver drafts."""

    async def replay_track_a(self, pg_pool: Any, neo4j_driver: Any | None = None) -> dict[str, int]:
        stats = {"patients": 0, "devices": 0, "incidents": 0, "caregiver_tiers": 0}
        if pg_pool is None:
            return stats

        async with pg_pool.acquire() as conn:
            telemetry_rows = await conn.fetch(
                "SELECT DISTINCT patient_id, device_id FROM telemetry_epochs"
            )
            incident_rows = await conn.fetch(
                "SELECT patient_id, incident_id, severity FROM safety_incidents"
            )
            caregiver_rows = await conn.fetch("SELECT patient_id, tier FROM caregiver_roster")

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
                    SET i.severity = $severity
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
                        created_at: $created_at
                    })
                    MERGE (p)-[r:HAS_DRAFT]->(n)
                    """,
                    patient_id=patient_id,
                    note_id=note_id,
                    text=text,
                    created_at=created_at,
                )
        return {
            "note_id": note_id,
            "patient_id": patient_id,
            "confirmed_by_human": False,
            "created_at": created_at,
        }
