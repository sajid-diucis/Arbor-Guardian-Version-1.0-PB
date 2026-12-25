"""incident_evidence_mcp: read-only evidence tools with a server-fixed person ID.

The person ID comes from server configuration and is never accepted from a
caller. Every tool call is appended to the hash-chained audit log.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import asyncpg
from explanation_agent import WINDOW_AFTER_MIN, WINDOW_BEFORE_MIN, parse_ts
from explanation_audit import WormAuditLog
from explanation_store import json_safe
from note_search import build_embedder, search_confirmed_notes


@dataclass
class IncidentEvidenceContext:
    pool: Any
    person_id: str
    audit: Any
    embedder: Any = None

    def record_call(self, tool: str, arguments: dict[str, Any], rows: int) -> None:
        entry = {
            "tool": tool,
            "person_id": self.person_id,
            "arguments": arguments,
            "rows": rows,
            "read_only": True,
        }
        self.audit.append(entry)
        print("MCP_AUDIT " + json.dumps(entry, ensure_ascii=False, sort_keys=True), flush=True)


def _record_payload(row: dict[str, Any]) -> dict[str, Any]:
    item = json_safe(row)
    if isinstance(item.get("payload"), str):
        try:
            item["payload"] = json.loads(str(item["payload"]))
        except json.JSONDecodeError:
            item["payload"] = {}
    return item


async def incident_timeline(
    ctx: IncidentEvidenceContext,
    incident_id: str,
    before_min: int = WINDOW_BEFORE_MIN,
    after_min: int = WINDOW_AFTER_MIN,
) -> dict[str, Any]:
    before_min = max(0, min(int(before_min), WINDOW_BEFORE_MIN))
    after_min = max(0, min(int(after_min), WINDOW_AFTER_MIN))
    records: list[dict[str, Any]] = []
    window_start_iso: str | None = None
    window_end_iso: str | None = None
    found = False
    async with ctx.pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            incident = await conn.fetchrow(
                "SELECT incident_id, created_at FROM safety_incidents "
                "WHERE incident_id = $1 AND patient_id = $2",
                incident_id,
                ctx.person_id,
            )
            if incident is not None:
                found = True
                alert_time = parse_ts(incident["created_at"])
                window_start = alert_time - timedelta(minutes=before_min)
                window_end = alert_time + timedelta(minutes=after_min)
                window_start_iso = window_start.isoformat()
                window_end_iso = window_end.isoformat()
                rows = await conn.fetch(
                    "SELECT record_id, event_id, occurred_at, source, kind, payload "
                    "FROM incident_records "
                    "WHERE patient_id = $1 AND occurred_at >= $2 AND occurred_at <= $3 "
                    "ORDER BY occurred_at ASC",
                    ctx.person_id,
                    window_start,
                    window_end,
                )
                records = [_record_payload(dict(row)) for row in rows]
    ctx.record_call(
        "get_incident_timeline",
        {"incident_id": incident_id, "before_min": before_min, "after_min": after_min},
        len(records),
    )
    return {
        "person_id": ctx.person_id,
        "incident_id": incident_id,
        "found": found,
        "window_start": window_start_iso,
        "window_end": window_end_iso,
        "records": records,
    }


async def personal_baseline(ctx: IncidentEvidenceContext) -> dict[str, Any]:
    async with ctx.pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            row = await conn.fetchrow(
                "SELECT intake_id, usual_sleep_time, usual_night_bathroom_trips, "
                "walking_aid, past_falls, hearing_problems, sight_problems, "
                "language, dialect FROM care_intakes "
                "WHERE patient_id = $1 ORDER BY created_at DESC LIMIT 1",
                ctx.person_id,
            )
    baseline = json_safe(dict(row)) if row is not None else None
    ctx.record_call("get_personal_baseline", {}, 1 if row is not None else 0)
    return {"person_id": ctx.person_id, "baseline": baseline}


async def search_notes(ctx: IncidentEvidenceContext, query: str) -> dict[str, Any]:
    embedder = ctx.embedder if ctx.embedder is not None else build_embedder("fake")
    async with ctx.pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            try:
                result = await search_confirmed_notes(conn, ctx.person_id, query, embedder)
            except asyncpg.UndefinedTableError:
                result = {
                    "person_id": ctx.person_id,
                    "query": query,
                    "vector_candidates": 0,
                    "keyword_candidates": 0,
                    "results": [],
                }
    ctx.record_call("search_confirmed_notes", {"query": query}, len(result["results"]))
    return result


def _load_fastmcp() -> Any:
    from mcp.server.fastmcp import FastMCP  # type: ignore[attr-defined]

    return FastMCP


def create_incident_evidence_mcp(
    ctx: IncidentEvidenceContext, *, host: str = "127.0.0.1", port: int = 8003
) -> Any:
    fastmcp_class = _load_fastmcp()
    mcp = fastmcp_class("incident_evidence_mcp", host=host, port=port)

    @mcp.tool()
    async def get_incident_timeline(
        incident_id: str,
        before_min: int = WINDOW_BEFORE_MIN,
        after_min: int = WINDOW_AFTER_MIN,
    ) -> dict[str, Any]:
        return await incident_timeline(ctx, incident_id, before_min, after_min)

    @mcp.tool()
    async def get_personal_baseline() -> dict[str, Any]:
        return await personal_baseline(ctx)

    @mcp.tool(name="search_confirmed_notes")
    async def search_confirmed_notes_tool(query: str) -> dict[str, Any]:
        return await search_notes(ctx, query)

    return mcp


def main() -> None:
    person_id = os.getenv("PERSON_ID", "").strip()
    if not person_id:
        raise SystemExit("PERSON_ID must be set; the server fixes the person")
    database_url = os.getenv(
        "DATABASE_URL", "postgresql://arbor:arbor@localhost:5432/arbor"
    )
    audit_path = os.getenv("AUDIT_LOG_PATH", "data/incident_evidence_audit.jsonl")
    host = os.getenv("MCP_HOST", "127.0.0.1")
    port = int(os.getenv("MCP_PORT", "8003"))

    async def run() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=3)
        ctx = IncidentEvidenceContext(
            pool=pool,
            person_id=person_id,
            audit=WormAuditLog(audit_path),
            embedder=build_embedder(os.getenv("EMBEDDER_MODE", "fake")),
        )
        mcp = create_incident_evidence_mcp(ctx, host=host, port=port)
        try:
            await mcp.run_streamable_http_async()
        finally:
            await pool.close()

    asyncio.run(run())


if __name__ == "__main__":
    main()
