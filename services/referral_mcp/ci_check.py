"""CI driver: one approved referral through referral_mcp into HAPI, read back,
and one unapproved referral that must be refused without creating anything.
Synthetic data only.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "care_pathway"))

from fhir_util import build_fhir_bundle  # noqa: E402

MCP_URL = "http://127.0.0.1:8005/mcp"
HAPI_BASE = "http://127.0.0.1:8080/fhir"
REFERRAL_TEXT = "Synthetic referral: please review sleep routine. Sample clinic data only."


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"referral check failed: {message}")


def service_request_count() -> int:
    response = httpx.get(f"{HAPI_BASE}/ServiceRequest?_summary=count", timeout=30.0)
    response.raise_for_status()
    body = response.json()
    return int(body["total"])


def wait_for_count(expected: int) -> int:
    count = service_request_count()
    for _ in range(20):
        if count == expected:
            return count
        time.sleep(1)
        count = service_request_count()
    return count


def make_bundle() -> dict[str, Any]:
    return build_fhir_bundle(
        note_id="ref-ci-0001",
        patient_id="p-synthetic-1",
        patient_name="Synthetic Patient",
        approved_by="nurse-rina",
        approved_at=datetime.now(UTC),
        incident={"severity": "P4"},
        referral_text=REFERRAL_TEXT,
    )


async def run_checks() -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    bundle = make_bundle()
    async with streamablehttp_client(MCP_URL) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = sorted(tool.name for tool in tools.tools)
            check("send_referral" in names and "read_referral" in names, f"tools: {names}")

            before = service_request_count()
            print(f"COUNT_BEFORE {before}", flush=True)
            unapproved = await session.call_tool(
                "send_referral", {"bundle": bundle, "approved_by_human": False}
            )
            refused = json.loads(unapproved.content[0].text)
            check(refused.get("refused") is True, f"unapproved not refused: {refused}")
            check(refused.get("sent") is False, f"unapproved sent: {refused}")
            check(
                wait_for_count(before) == before,
                "unapproved referral must not create any resource",
            )
            print("UNAPPROVED_REFUSED " + json.dumps(refused, sort_keys=True), flush=True)

            approved = await session.call_tool(
                "send_referral",
                {"bundle": bundle, "approved_by_human": True, "approved_by": "nurse-rina"},
            )
            sent = json.loads(approved.content[0].text)
            check(sent.get("sent") is True, f"approved not sent: {sent}")
            resource_id = str(sent.get("resource_id", ""))
            check(resource_id.startswith("ServiceRequest/"), f"resource id: {sent}")
            after = wait_for_count(before + 1)
            print(f"COUNT_AFTER {after} (expected {before + 1})", flush=True)
            check(
                after == before + 1,
                f"approved referral must create exactly one ServiceRequest; got {after}",
            )
            print("APPROVED_SENT " + json.dumps(sent, sort_keys=True), flush=True)

            read_back = await session.call_tool("read_referral", {"resource_id": resource_id})
            resource = json.loads(read_back.content[0].text)
            check(
                resource.get("resourceType") == "ServiceRequest",
                f"read-back type: {resource.get('resourceType')}",
            )
            check(
                resource.get("note", [{}])[0].get("text") == REFERRAL_TEXT,
                "read-back referral text mismatch",
            )
            check(
                str(resource.get("subject", {}).get("reference", "")).startswith("Patient/"),
                f"read-back subject not rewritten: {resource.get('subject')}",
            )
            print("READ_BACK_OK " + resource_id, flush=True)

    return {
        "synthetic": True,
        "tool_names": names,
        "unapproved_refused": True,
        "resource_id": resource_id,
        "composition_id": sent.get("composition_id"),
        "read_back_matches": True,
        "count_before": before,
        "count_after": before + 1,
    }


async def wait_for_mcp() -> None:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    last_error: Exception | None = None
    for _ in range(60):
        try:
            async with streamablehttp_client(MCP_URL) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
            return
        except Exception as exc:  # noqa: BLE001 - readiness polling
            last_error = exc
            await asyncio.sleep(2)
    raise SystemExit(f"referral_mcp not ready: {last_error}")


def main() -> None:
    async def run() -> dict[str, Any]:
        await wait_for_mcp()
        return await run_checks()

    report = asyncio.run(run())
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "referral_check.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print("REFERRAL_CHECK_PASSED " + json.dumps(report, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
