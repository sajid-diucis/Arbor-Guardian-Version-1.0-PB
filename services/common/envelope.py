from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

PROVENANCE_DETERMINISTIC_EDGE_GATE = "DETERMINISTIC_EDGE_GATE"
NAMESPACE_EVENT = uuid.UUID("9dbfa4b1-5f4b-4d7d-9c5f-9e2c4d3e6f7a")


class SafetyEnvelope(BaseModel):
    """Single event/incident contract shared by Stage 1, the gate, and the cloud.

    Stage 1 creates the `event_id` once per episode. The Local Safety Gate derives a
    stable `incident_id` from `policy_hash` + `event_id` so every retry of the same
    episode updates one incident instead of creating many.
    """

    event_id: str = Field(min_length=1)
    incident_id: str = Field(default="", description="Derived by the Local Safety Gate")
    tenant_id: str = Field(min_length=1)
    patient_id: str = Field(min_length=1)
    device_id: str = Field(min_length=1, description="Sensor that observed the event")
    gateway_id: str = Field(min_length=1, description="Gateway that signs the payload")
    severity: str = Field(min_length=1)
    code: str = Field(min_length=1)
    reason: str = ""
    policy_hash: str = Field(min_length=1)
    provenance: Literal["DETERMINISTIC_EDGE_GATE", ""] = ""
    device_ts: float | None = None
    seq_no: int | None = None
    offline_dispatched: bool = False

    @field_validator("severity")
    @classmethod
    def _normalize_severity(cls, value: str) -> str:
        return value.upper()

    @staticmethod
    def derive_incident_id(policy_hash: str, event_id: str) -> str:
        """Stable incident id; same policy+event id always maps to the same incident."""
        return str(uuid.uuid5(NAMESPACE_EVENT, f"{policy_hash}:{event_id}"))

    def signature_payload(self) -> dict[str, Any]:
        """Exact field set signed by the Local Safety Gate after provenance is set."""
        data = self.model_dump(mode="json")
        return data


class SafetyEnvelopeWire(BaseModel):
    """Legacy-tolerant payload used on the MQTT classified topic."""

    event_id: str
    severity: str
    code: str
    reason: str = ""
    policy_hash: str
    tenant_id: str = ""
    patient_id: str = ""
    device_id: str = ""
    gateway_id: str = ""
    incident_id: str = ""
    provenance: str = ""
    device_ts: float | None = None
    seq_no: int | None = None
    offline_dispatched: bool = False
