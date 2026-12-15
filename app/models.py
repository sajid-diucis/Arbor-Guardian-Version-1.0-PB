from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Severity(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


# Precedence is a safety invariant: P1 > P2 > P4 > P3.
SEVERITY_ORDER: tuple[Severity, ...] = (Severity.P1, Severity.P2, Severity.P4, Severity.P3)
SEVERITY_RANK: dict[Severity, int] = {sev: idx for idx, sev in enumerate(SEVERITY_ORDER)}
CRITICAL_SEVERITIES: frozenset[Severity] = frozenset((Severity.P1, Severity.P2))


class SessionMode(str, Enum):
    ATTENDED_DAYTIME = "ATTENDED_DAYTIME"
    UNATTENDED_DAYTIME = "UNATTENDED_DAYTIME"
    NOCTURNAL = "NOCTURNAL"


class TelemetryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    device_id: str
    occurred_at: datetime
    severity: Severity
    event_type: str
    session_mode: SessionMode
    bed_present: bool
    privacy_paused: bool = False
    profiling_opt_out: bool = False
    offline_dispatched: bool = False
    biometrics: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("severity", mode="before")
    @classmethod
    def normalize_severity(cls, value: object) -> object:
        if isinstance(value, str):
            return value.upper()
        return value


class SafetyDecision(BaseModel):
    event_id: str
    severity: Severity
    allowed: bool
    reason: str
    offline_dispatched: bool = False
    biometrics_redacted: bool = False
    policy_hash: str = ""
    dialed: bool = False
    llm_called: bool = False
    article_50_label: bool = False


class CloudReceipt(BaseModel):
    event_id: str
    audited: bool
    dialed: bool
    duplicate_suppressed: bool
    policy_hash: str


class ConsentRecord(BaseModel):
    user_id: str
    profiling_opt_out: bool
    granted_at: datetime
    revoked_at: datetime | None = None

    @property
    def revoked(self) -> bool:
        return self.revoked_at is not None
