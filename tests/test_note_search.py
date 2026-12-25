"""Unit tests for hybrid confirmed-note search and its MCP tool."""

from __future__ import annotations

import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "event_explanation"))

import asyncpg  # noqa: E402
import incident_evidence_mcp as evidence  # noqa: E402
import note_search  # noqa: E402
from note_search import (  # noqa: E402
    BEST_RESULTS,
    CANDIDATES_PER_CHANNEL,
    EMBEDDING_DIM,
    FakeEmbedder,
    index_confirmed_notes,
    note_document,
    reciprocal_rank_fusion,
    search_confirmed_notes,
)


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def test_fake_embedder_is_deterministic_normalized_and_token_sensitive() -> None:
    embedder = FakeEmbedder()
    first = embedder.embed(["জ্বর কমেছে", "fever went down"])[0]
    again = embedder.embed(["জ্বর কমেছে"])[0]
    assert first == again
    assert len(first) == EMBEDDING_DIM
    assert math.isclose(_cosine(first, first), 1.0, rel_tol=1e-6)
    same_words = embedder.embed(["জ্বর কমেছে পরিবার"])[0]
    unrelated = embedder.embed(["completely different tokens here"])[0]
    assert _cosine(first, same_words) > _cosine(first, unrelated)


def test_fusion_keeps_best_four_and_boosts_overlap() -> None:
    vector_ids = [f"v{index}" for index in range(10)]
    keyword_ids = [f"k{index}" for index in range(10)]
    vector_ids[3] = "shared"
    keyword_ids[7] = "shared"
    fused = reciprocal_rank_fusion(vector_ids, keyword_ids)
    assert len(fused) == BEST_RESULTS
    assert fused[0]["note_id"] == "shared"
    assert fused[0]["channels"] == ["keyword", "vector"]
    assert fused[1]["note_id"] in {"v0", "k0"}
    scores = [item["score"] for item in fused]
    assert scores == sorted(scores, reverse=True)


def test_note_document_reads_jsonb_string_and_lines() -> None:
    lines = [{"text_en": "fever down", "text_bn": "জ্বর কমেছে"}]
    assert note_document(lines) == "fever down জ্বর কমেছে"
    assert note_document(json.dumps(lines, ensure_ascii=False)) == "fever down জ্বর কমেছে"


def test_keyword_query_ors_tokens_for_recall() -> None:
    assert note_search._or_tsquery("জ্বর কমা") == "জ্বর | কমা"
    assert note_search._or_tsquery("bed exit!") == "bed | exit"
    assert note_search._or_tsquery("!!!") == ""


class SearchConn:
    def __init__(self) -> None:
        self.statements: list[str] = []
        self.args: list[tuple[Any, ...]] = []
        self.vector_rows = [
            {
                "note_id": f"v{index}",
                "document": f"doc v{index}",
                "confirmed_at": datetime(2026, 1, 1, tzinfo=UTC),
            }
            for index in range(10)
        ]
        self.keyword_rows = [
            {
                "note_id": f"k{index}",
                "document": f"doc k{index}",
                "confirmed_at": datetime(2026, 1, 1, tzinfo=UTC),
            }
            for index in range(10)
        ]
        self.keyword_rows[2]["note_id"] = "v1"
        self.keyword_rows[2]["document"] = "doc v1"

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.statements.append(query)
        self.args.append(args)
        if "<=>" in query:
            return self.vector_rows
        return self.keyword_rows


async def test_search_filters_person_and_returns_best_four() -> None:
    conn = SearchConn()
    result = await search_confirmed_notes(conn, "p1", "জ্বর", FakeEmbedder())
    assert result["person_id"] == "p1"
    assert result["vector_candidates"] == CANDIDATES_PER_CHANNEL
    assert result["keyword_candidates"] == CANDIDATES_PER_CHANNEL
    assert len(result["results"]) == BEST_RESULTS
    assert all("p1" in args for args in conn.args)
    assert conn.args[0][3] == CANDIDATES_PER_CHANNEL
    assert conn.args[1][2] == CANDIDATES_PER_CHANNEL
    assert "patient_id = $1" in conn.statements[0]
    assert "patient_id = $1" in conn.statements[1]
    boosted = next(item for item in result["results"] if item["note_id"] == "v1")
    assert boosted["channels"] == ["keyword", "vector"]
    assert boosted["document"] == "doc v1"


class IndexConn:
    def __init__(self) -> None:
        self.inserts: list[tuple[Any, ...]] = []
        self.executed: list[str] = []

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        return [
            {
                "note_id": "n1",
                "patient_id": "p1",
                "lines": json.dumps([{"text_en": "fever down", "text_bn": "জ্বর"}]),
                "approved_at": datetime(2026, 1, 1, tzinfo=UTC),
            }
        ]

    async def execute(self, query: str, *args: Any) -> str:
        self.executed.append(query)
        if query.startswith("INSERT INTO note_search_index"):
            self.inserts.append(args)
            return "INSERT 0 1"
        return "DELETE 0"


async def test_indexer_embeds_confirmed_notes_and_prunes_stale() -> None:
    conn = IndexConn()
    indexed = await index_confirmed_notes(conn, FakeEmbedder())
    assert indexed == 1
    assert len(conn.inserts) == 1
    note_id, patient_id, document, vector, embedder_id, _confirmed = conn.inserts[0]
    assert (note_id, patient_id) == ("n1", "p1")
    assert "fever down" in document and "জ্বর" in document
    assert vector.startswith("[") and vector.endswith("]")
    assert embedder_id == FakeEmbedder.embedder_id
    assert any(query.startswith("DELETE FROM note_search_index") for query in conn.executed)


class FakeTransaction:
    async def __aenter__(self) -> FakeTransaction:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False


class McpConn(SearchConn):
    def __init__(self) -> None:
        super().__init__()
        self.readonly_flags: list[bool] = []

    def transaction(self, readonly: bool = False) -> FakeTransaction:
        self.readonly_flags.append(readonly)
        return FakeTransaction()


class FakeAcquire:
    def __init__(self, conn: McpConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> McpConn:
        return self.conn

    async def __aexit__(self, *args: Any) -> bool:
        return False


class FakePool:
    def __init__(self, conn: McpConn) -> None:
        self.conn = conn

    def acquire(self) -> FakeAcquire:
        return FakeAcquire(self.conn)


class FakeAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def append(self, entry: dict[str, Any]) -> str:
        self.entries.append(entry)
        return "hash"


async def test_mcp_search_tool_is_person_fixed_read_only_and_audited() -> None:
    conn = McpConn()
    audit = FakeAudit()
    ctx = evidence.IncidentEvidenceContext(
        pool=FakePool(conn), person_id="p1", audit=audit, embedder=FakeEmbedder()
    )
    result = await evidence.search_notes(ctx, "fever")
    assert result["person_id"] == "p1"
    assert len(result["results"]) == BEST_RESULTS
    assert conn.readonly_flags == [True]
    assert audit.entries[-1]["tool"] == "search_confirmed_notes"
    assert audit.entries[-1]["person_id"] == "p1"
    assert audit.entries[-1]["read_only"] is True
    mcp = evidence.create_incident_evidence_mcp(ctx)
    tools = await mcp.list_tools()
    names = sorted(tool.name for tool in tools)
    assert names == [
        "get_incident_timeline",
        "get_personal_baseline",
        "search_confirmed_notes",
    ]
    search_tool = next(tool for tool in tools if tool.name == "search_confirmed_notes")
    properties = search_tool.inputSchema.get("properties", {})
    assert "query" in properties
    assert "patient_id" not in properties
    assert "person_id" not in properties


async def test_mcp_search_survives_missing_index_table() -> None:
    class MissingTableConn(McpConn):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            raise asyncpg.UndefinedTableError("relation does not exist")

    conn = MissingTableConn()
    ctx = evidence.IncidentEvidenceContext(
        pool=FakePool(conn), person_id="p1", audit=FakeAudit()
    )
    result = await evidence.search_notes(ctx, "জ্বর")
    assert result["results"] == []
    assert result["person_id"] == "p1"


def test_build_embedder_defaults_to_fake() -> None:
    assert note_search.build_embedder("fake").embedder_id == FakeEmbedder.embedder_id
