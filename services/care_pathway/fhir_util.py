"""FHIR R4 (4.3.0) document Bundle for the clinic referral.

Composition is the first entry, followed by Patient, Consent, ServiceRequest,
Observation and Provenance. fhir.resources R4B models validate the bundle.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fhir.resources.R4B.bundle import Bundle


def _coding(system: str, code: str, display: str) -> dict[str, Any]:
    return {"system": system, "code": code, "display": display}


def _iso(value: datetime | str | None) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        return value
    return datetime.now().astimezone().isoformat()


def build_fhir_bundle(
    *,
    note_id: str,
    patient_id: str,
    patient_name: str,
    approved_by: str,
    approved_at: datetime | str,
    incident: dict[str, Any] | None,
    referral_text: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    timestamp = _iso(now or approved_at)
    incident_text = incident.get("severity") if incident else "not known"
    bundle: dict[str, Any] = {
        "resourceType": "Bundle",
        "id": str(note_id),
        "type": "document",
        "timestamp": timestamp,
        "entry": [
            {
                "fullUrl": "urn:uuid:composition",
                "resource": {
                    "resourceType": "Composition",
                    "id": "composition",
                    "status": "final",
                    "type": {"coding": [_coding("http://loinc.org", "55107-7", "Referral note")]},
                    "subject": {"reference": "urn:uuid:patient"},
                    "date": timestamp,
                    "author": [{"display": approved_by}],
                    "title": "Arbor Guardian referral note",
                    "section": [
                        {
                            "title": "Referral note",
                            "text": {
                                "status": "generated",
                                "div": (
                                    '<div xmlns="http://www.w3.org/1999/xhtml">'
                                    f"{referral_text}</div>"
                                ),
                            },
                        }
                    ],
                },
            },
            {
                "fullUrl": "urn:uuid:patient",
                "resource": {
                    "resourceType": "Patient",
                    "id": "patient",
                    "name": [{"text": patient_name or patient_id}],
                },
            },
            {
                "fullUrl": "urn:uuid:consent",
                "resource": {
                    "resourceType": "Consent",
                    "id": "consent",
                    "status": "active",
                    "scope": {
                        "coding": [
                            _coding(
                                "http://terminology.hl7.org/CodeSystem/consentscope",
                                "treatment",
                                "Treatment",
                            )
                        ]
                    },
                    "category": [
                        {
                            "coding": [
                                _coding(
                                    "http://terminology.hl7.org/CodeSystem/consentcategorycodes",
                                    "carecoordination",
                                    "Care Coordination",
                                )
                            ]
                        }
                    ],
                    "patient": {"reference": "urn:uuid:patient"},
                    "dateTime": timestamp,
                },
            },
            {
                "fullUrl": "urn:uuid:service-request",
                "resource": {
                    "resourceType": "ServiceRequest",
                    "id": "service-request",
                    "status": "active",
                    "intent": "plan",
                    "subject": {"reference": "urn:uuid:patient"},
                    "authoredOn": timestamp,
                    "requester": {"display": approved_by},
                    "note": [
                        {
                            "text": referral_text,
                        }
                    ],
                },
            },
            {
                "fullUrl": "urn:uuid:observation",
                "resource": {
                    "resourceType": "Observation",
                    "id": "observation",
                    "status": "final",
                    "code": {
                        "coding": [
                            _coding(
                                "http://loinc.org",
                                "75310-3",
                                "Clinical findings Narrative",
                            )
                        ]
                    },
                    "subject": {"reference": "urn:uuid:patient"},
                    "effectiveDateTime": timestamp,
                    "valueString": f"Incident level: {incident_text}",
                },
            },
            {
                "fullUrl": "urn:uuid:provenance",
                "resource": {
                    "resourceType": "Provenance",
                    "id": "provenance",
                    "target": [{"reference": "urn:uuid:composition"}],
                    "recorded": timestamp,
                    "agent": [
                        {
                            "type": {
                                "coding": [
                                    _coding(
                                        "http://terminology.hl7.org/CodeSystem/provenance-participant-type",
                                        "author",
                                        "Author",
                                    )
                                ]
                            },
                            "who": {"display": approved_by},
                        }
                    ],
                },
            },
        ],
    }
    Bundle.model_validate(bundle)
    return bundle
