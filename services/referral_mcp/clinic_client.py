"""HAPI FHIR clinic client for the existing care-pathway referral document Bundle.

The referral document Bundle (Composition first, urn:uuid cross-references) is
converted to a FHIR transaction Bundle so the clinic server assigns resource
ids and rewrites internal references. Sending requires an explicit human
approval flag plus the approving person's name; without it nothing is sent.
Synthetic data only.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

RESOURCE_ID_RE = re.compile(r"^[A-Za-z]+/[A-Za-z0-9][A-Za-z0-9\-.]*$")


class ApprovalRequiredError(RuntimeError):
    """Raised when a referral send is attempted without explicit human approval."""


def _audit(entry: dict[str, Any]) -> None:
    print("REFERRAL_MCP_AUDIT " + json.dumps(entry, ensure_ascii=False, sort_keys=True), flush=True)


def document_to_transaction(bundle: dict[str, Any]) -> dict[str, Any]:
    if bundle.get("resourceType") != "Bundle":
        raise ValueError("referral output must be a FHIR Bundle")
    entries = bundle.get("entry") or []
    if not entries or entries[0].get("resource", {}).get("resourceType") != "Composition":
        raise ValueError("referral document Bundle must start with a Composition")
    transaction_entries: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        resource = dict(entry["resource"])
        resource_type = str(resource["resourceType"])
        resource.pop("id", None)
        full_url = str(entry.get("fullUrl") or f"urn:uuid:entry-{index}")
        transaction_entries.append(
            {
                "fullUrl": full_url,
                "resource": resource,
                "request": {"method": "POST", "url": resource_type},
            }
        )
    return {"resourceType": "Bundle", "type": "transaction", "entry": transaction_entries}


def _resource_id_from_location(location: str) -> str:
    return location.split("/_history/")[0]


class ReferralClinicClient:
    def __init__(
        self,
        base_url: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.transport = transport
        self.timeout = timeout

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url, transport=self.transport, timeout=self.timeout
        )

    async def send_referral(
        self,
        bundle: dict[str, Any],
        *,
        approved_by_human: bool,
        approved_by: str,
    ) -> dict[str, Any]:
        if not approved_by_human or not approved_by.strip():
            _audit({"action": "SEND_REFUSED", "reason": "human approval required"})
            raise ApprovalRequiredError(
                "sending a referral requires approved_by_human=True and approved_by"
            )
        transaction = document_to_transaction(bundle)
        async with self._client() as client:
            response = await client.post(
                "/",
                json=transaction,
                headers={"Content-Type": "application/fhir+json"},
            )
            response.raise_for_status()
            reply = response.json()
        request_entries = transaction["entry"]
        reply_entries = reply.get("entry") or []
        if len(reply_entries) != len(request_entries):
            raise ValueError("clinic transaction response entry count mismatch")
        sent: list[dict[str, Any]] = []
        for request_entry, reply_entry in zip(request_entries, reply_entries, strict=True):
            response_part = reply_entry.get("response") or {}
            location = str(response_part.get("location") or "")
            if not location:
                raise ValueError("clinic transaction response missing resource location")
            sent.append(
                {
                    "resource_type": request_entry["resource"]["resourceType"],
                    "resource_id": _resource_id_from_location(location),
                    "status": str(response_part.get("status", "")),
                }
            )
        by_type = {item["resource_type"]: item["resource_id"] for item in sent}
        result = {
            "sent": True,
            "approved_by": approved_by,
            "resource_id": by_type.get("ServiceRequest", ""),
            "composition_id": by_type.get("Composition", ""),
            "entries": sent,
        }
        _audit({"action": "SEND_APPROVED", "approved_by": approved_by, **result})
        return result

    async def read_referral(self, resource_id: str) -> dict[str, Any]:
        if not RESOURCE_ID_RE.match(resource_id):
            raise ValueError("resource_id must look like 'ResourceType/id'")
        async with self._client() as client:
            response = await client.get(
                f"/{resource_id}", headers={"Accept": "application/fhir+json"}
            )
            response.raise_for_status()
            resource: dict[str, Any] = response.json()
        _audit({"action": "READ_BACK", "resource_id": resource_id})
        return resource
