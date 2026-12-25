"""referral_mcp: MCP tools that forward approved referrals to a sample HAPI clinic.

Tools: send_referral (requires approved_by_human=True + approved_by) and
read_referral. Unapproved sends are refused before any network call.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from clinic_client import ApprovalRequiredError, ReferralClinicClient


def _load_fastmcp() -> Any:
    from mcp.server.fastmcp import FastMCP  # type: ignore[attr-defined]

    return FastMCP


def create_referral_mcp(
    client: ReferralClinicClient, *, host: str = "127.0.0.1", port: int = 8005
) -> Any:
    fastmcp_class = _load_fastmcp()
    mcp = fastmcp_class("referral_mcp", host=host, port=port)

    @mcp.tool()
    async def send_referral(
        bundle: dict[str, Any],
        approved_by_human: bool = False,
        approved_by: str = "",
    ) -> dict[str, Any]:
        try:
            return await client.send_referral(
                bundle, approved_by_human=approved_by_human, approved_by=approved_by
            )
        except ApprovalRequiredError as exc:
            return {"sent": False, "refused": True, "reason": str(exc)}

    @mcp.tool()
    async def read_referral(resource_id: str) -> dict[str, Any]:
        return await client.read_referral(resource_id)

    return mcp


def main() -> None:
    base_url = os.getenv("HAPI_FHIR_BASE_URL", "http://127.0.0.1:8080/fhir")
    host = os.getenv("MCP_HOST", "127.0.0.1")
    port = int(os.getenv("MCP_PORT", "8005"))
    client = ReferralClinicClient(base_url)
    mcp = create_referral_mcp(client, host=host, port=port)
    asyncio.run(mcp.run_streamable_http_async())


if __name__ == "__main__":
    main()
