from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "referral_mcp"))
sys.path.insert(0, str(ROOT / "services" / "care_pathway"))

from clinic_client import (  # noqa: E402
    ApprovalRequiredError,
    ReferralClinicClient,
    document_to_transaction,
)
from fhir_util import build_fhir_bundle  # noqa: E402

REFERRAL_TEXT = "Synthetic referral for unit tests only."


def make_bundle() -> dict[str, Any]:
    return build_fhir_bundle(
        note_id="ref-test-1",
        patient_id="p-synthetic",
        patient_name="Synthetic Patient",
        approved_by="nurse-rina",
        approved_at=datetime(2026, 1, 1, tzinfo=UTC),
        incident={"severity": "P4"},
        referral_text=REFERRAL_TEXT,
    )


def test_document_to_transaction_preserves_references() -> None:
    bundle = make_bundle()
    transaction = document_to_transaction(bundle)
    assert transaction["resourceType"] == "Bundle"
    assert transaction["type"] == "transaction"
    entries = transaction["entry"]
    assert len(entries) == len(bundle["entry"])
    assert entries[0]["resource"]["resourceType"] == "Composition"
    for entry in entries:
        assert entry["request"] == {
            "method": "POST",
            "url": entry["resource"]["resourceType"],
        }
        assert "id" not in entry["resource"]
        assert entry["fullUrl"].startswith("urn:uuid:")
    assert entries[0]["resource"]["subject"]["reference"] == "urn:uuid:patient"


def test_invalid_bundles_are_rejected() -> None:
    with pytest.raises(ValueError):
        document_to_transaction({"resourceType": "Patient"})
    with pytest.raises(ValueError):
        document_to_transaction({"resourceType": "Bundle", "entry": []})
    with pytest.raises(ValueError):
        document_to_transaction(
            {
                "resourceType": "Bundle",
                "entry": [{"resource": {"resourceType": "Patient"}}],
            }
        )


LOCATIONS = {
    "Composition": "Composition/10/_history/1",
    "Patient": "Patient/11/_history/1",
    "Consent": "Consent/12/_history/1",
    "ServiceRequest": "ServiceRequest/13/_history/1",
    "Observation": "Observation/14/_history/1",
    "Provenance": "Provenance/15/_history/1",
}


def clinic_handler(request: httpx.Request) -> httpx.Response:
    if request.method == "POST":
        assert request.url.path == "/fhir/"
        body = json.loads(request.content)
        assert body["type"] == "transaction"
        entries = [
            {
                "response": {
                    "status": "201 Created",
                    "location": LOCATIONS[entry["resource"]["resourceType"]],
                }
            }
            for entry in body["entry"]
        ]
        return httpx.Response(
            200, json={"resourceType": "Bundle", "type": "transaction-response", "entry": entries}
        )
    assert request.url.path == "/fhir/ServiceRequest/13"
    return httpx.Response(
        200,
        json={
            "resourceType": "ServiceRequest",
            "id": "13",
            "status": "active",
            "intent": "plan",
            "subject": {"reference": "Patient/11"},
            "note": [{"text": REFERRAL_TEXT}],
        },
    )


async def test_approved_send_returns_id_and_reads_back() -> None:
    client = ReferralClinicClient(
        "http://clinic.test/fhir", transport=httpx.MockTransport(clinic_handler)
    )
    sent = await client.send_referral(
        make_bundle(), approved_by_human=True, approved_by="nurse-rina"
    )
    assert sent["sent"] is True
    assert sent["resource_id"] == "ServiceRequest/13"
    assert sent["composition_id"] == "Composition/10"
    assert len(sent["entries"]) == 6
    resource = await client.read_referral(sent["resource_id"])
    assert resource["resourceType"] == "ServiceRequest"
    assert resource["note"][0]["text"] == REFERRAL_TEXT
    assert resource["subject"]["reference"] == "Patient/11"


def forbidden_handler(request: httpx.Request) -> httpx.Response:
    raise AssertionError("unapproved referral must not touch the network")


@pytest.mark.parametrize(
    ("flag", "name"), [(False, "nurse-rina"), (False, ""), (True, "   ")]
)
async def test_unapproved_send_is_refused_without_network(flag: bool, name: str) -> None:
    client = ReferralClinicClient(
        "http://clinic.test/fhir", transport=httpx.MockTransport(forbidden_handler)
    )
    with pytest.raises(ApprovalRequiredError):
        await client.send_referral(make_bundle(), approved_by_human=flag, approved_by=name)


@pytest.mark.parametrize(
    "resource_id", ["../secrets", "http://evil/x", "Patient", "Patient/1/../../x", "Patient/..", ""]
)
async def test_read_referral_rejects_malformed_ids(resource_id: str) -> None:
    client = ReferralClinicClient(
        "http://clinic.test/fhir", transport=httpx.MockTransport(forbidden_handler)
    )
    with pytest.raises(ValueError):
        await client.read_referral(resource_id)


async def test_missing_location_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        entries = [{"response": {"status": "201 Created"}} for _ in body["entry"]]
        return httpx.Response(
            200, json={"resourceType": "Bundle", "type": "transaction-response", "entry": entries}
        )

    client = ReferralClinicClient(
        "http://clinic.test/fhir", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ValueError):
        await client.send_referral(
            make_bundle(), approved_by_human=True, approved_by="nurse-rina"
        )
