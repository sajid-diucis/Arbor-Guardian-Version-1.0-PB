from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from typing import Literal

AppointmentStatus = Literal["DRAFT_PENDING_HUMAN_CONFIRM", "CONFIRMED_BY_HUMAN"]


class AppointmentPolicyMismatchError(RuntimeError):
    pass


class AppointmentNotConfirmedError(RuntimeError):
    pass


@dataclass(frozen=True)
class AppointmentDraft:
    patient_id: str
    proposed_slot_iso: str
    reason: str
    policy_hash: str
    correlation_id: str
    status: AppointmentStatus = "DRAFT_PENDING_HUMAN_CONFIRM"
    confirmed_by_human: bool = False
    booked: bool = False


def create_draft_appointment(
    patient_id: str,
    proposed_slot_iso: str,
    reason: str,
    policy_hash: str,
    correlation_id: str | None = None,
) -> AppointmentDraft:
    """Create a human-confirmable appointment draft; never book automatically."""
    return AppointmentDraft(
        patient_id=patient_id,
        proposed_slot_iso=proposed_slot_iso,
        reason=reason,
        policy_hash=policy_hash,
        correlation_id=correlation_id or uuid.uuid4().hex,
    )


def human_confirm_appointment(
    draft: AppointmentDraft, clinician_id: str, policy_hash: str
) -> AppointmentDraft:
    if draft.policy_hash != policy_hash:
        raise AppointmentPolicyMismatchError("appointment policy_hash mismatch")
    return replace(
        draft,
        status="CONFIRMED_BY_HUMAN",
        confirmed_by_human=True,
        correlation_id=draft.correlation_id,
    )


def book_appointment(draft: AppointmentDraft, clinician_id: str) -> AppointmentDraft:
    if not draft.confirmed_by_human or draft.status != "CONFIRMED_BY_HUMAN":
        raise AppointmentNotConfirmedError("appointment must be human-confirmed before booking")
    return replace(draft, booked=True, correlation_id=draft.correlation_id)
