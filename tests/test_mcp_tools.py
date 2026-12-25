"""Call every AI-governance MCP tool over the MCP protocol.

By default the test launches ``services/ai_governance/mcp_service.py`` on a free
local port and talks to it with the MCP streamable-HTTP client. Set
``MCP_BASE_URL`` to point at an already-running service (for example the
``ai-governance-mcp`` Docker container on the private CI network) and the same
assertions run against it without spawning a local process.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "services" / "ai_governance" / "mcp_service.py"
PATIENT = "p-mcp"

EXPECTED_TOOLS = {
    "wellness_timeline_mcp": "timeline",
    "caregiver_brief_mcp": "brief",
    "consent_policy_mcp": "consent_policy_tool",
    "guardrail_mcp": "guardrail",
}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def base_url() -> Any:
    external = os.getenv("MCP_BASE_URL", "")
    if external:
        yield external.rstrip("/")
        return

    port = _free_port()
    env = dict(
        os.environ,
        MCP_PORT=str(port),
        PYTHONPATH=str(ROOT / "services" / "ai_governance"),
    )
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, str(SERVICE)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", port), 0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("mcp_service did not start listening")
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


async def _call(
    base_url: str, server: str, tool: str, args: dict[str, Any]
) -> tuple[list[str], Any]:
    url = f"{base_url}/{server}/mcp"
    async with streamablehttp_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            result = await session.call_tool(tool, args)
            return [item.name for item in listed.tools], result


async def test_every_server_exposes_its_tool(base_url: str) -> None:
    for server, tool in EXPECTED_TOOLS.items():
        tools, _ = await _call(base_url, server, tool, _args_for(tool))
        assert tools == [tool], f"{server} exposed {tools}"


def _args_for(tool: str) -> dict[str, Any]:
    if tool == "timeline":
        return {"patient_id": PATIENT, "hours": 6}
    if tool == "brief":
        return {"patient_id": PATIENT, "notes": ["slept well", "ate breakfast"]}
    if tool == "consent_policy_tool":
        return {"patient_id": PATIENT, "request_purpose": "RAG_RETRIEVAL"}
    return {"text": "a general wellness note", "threshold": 0.5}


async def test_timeline_tool(base_url: str) -> None:
    _, result = await _call(
        base_url, "wellness_timeline_mcp", "timeline", {"patient_id": PATIENT, "hours": 6}
    )
    assert not result.isError
    data = result.structuredContent
    assert data["patient_id"] == PATIENT
    assert data["t_i95_min"] == 15.0
    assert isinstance(data["restlessness"], list)
    assert isinstance(data["temp_c"], list)


async def test_caregiver_brief_tool(base_url: str) -> None:
    _, result = await _call(
        base_url,
        "caregiver_brief_mcp",
        "brief",
        {"patient_id": PATIENT, "notes": ["slept well"]},
    )
    assert not result.isError
    data = result.structuredContent
    assert data["patient_id"] == PATIENT
    assert "slept well" in data["brief_en"]
    assert data["ai_generated"] is True
    assert "Article 50" in data["labels"]["en"]
    assert data["brief_bn"]


async def test_consent_policy_tool(base_url: str) -> None:
    _, result = await _call(
        base_url,
        "consent_policy_mcp",
        "consent_policy_tool",
        {"patient_id": PATIENT, "request_purpose": "RAG_RETRIEVAL"},
    )
    assert not result.isError
    data = result.structuredContent
    assert data["consent_status"] == "ACTIVE"
    assert data["profile_ok"] is True
    assert data["request_purpose"] == "RAG_RETRIEVAL"


async def test_consent_policy_blocks_profiling(base_url: str) -> None:
    _, result = await _call(
        base_url,
        "consent_policy_mcp",
        "consent_policy_tool",
        {"patient_id": PATIENT, "request_purpose": "PROFILING"},
    )
    assert not result.isError
    assert result.structuredContent["profile_ok"] is False


async def test_guardrail_tool_allows_wellness(base_url: str) -> None:
    _, result = await _call(
        base_url, "guardrail_mcp", "guardrail", {"text": "a general wellness note"}
    )
    assert not result.isError
    data = result.structuredContent
    assert data["blocked"] is False
    assert data["ai_generated"] is True


async def test_guardrail_tool_blocks_diagnostic(base_url: str) -> None:
    _, result = await _call(
        base_url,
        "guardrail_mcp",
        "guardrail",
        {"text": "consider medication dosage for diabetes", "threshold": 0.5},
    )
    assert result.isError
