"""Hybrid pgvector + keyword search over confirmed referral notes.

Each channel returns 10 candidates; reciprocal-rank fusion keeps the best 4.
BGE-M3 is the production embedder; normal CI uses a small deterministic fake.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import unicodedata
from datetime import datetime
from typing import Any, Protocol

EMBEDDING_DIM = 1024
CANDIDATES_PER_CHANNEL = 10
BEST_RESULTS = 4
RRF_K = 60
FAKE_EMBEDDER_ID = "fake-hash-v1"
BGE_M3_MODEL_ID = "BAAI/bge-m3"

_SCHEMA = (
    "CREATE EXTENSION IF NOT EXISTS vector;",
    """
    CREATE TABLE IF NOT EXISTS note_search_index (
        note_id UUID PRIMARY KEY,
        patient_id TEXT NOT NULL,
        document TEXT NOT NULL,
        embedding vector(1024) NOT NULL,
        embedder_id TEXT NOT NULL,
        confirmed_at TIMESTAMPTZ NOT NULL,
        tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', document)) STORED,
        indexed_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    "CREATE INDEX IF NOT EXISTS note_search_patient_idx ON note_search_index (patient_id);",
    "CREATE INDEX IF NOT EXISTS note_search_tsv_idx ON note_search_index USING gin (tsv);",
    """
    CREATE INDEX IF NOT EXISTS note_search_embedding_idx
        ON note_search_index USING hnsw (embedding vector_cosine_ops);
    """,
)


class Embedder(Protocol):
    embedder_id: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _tokens(text: str) -> list[str]:
    tokens: list[str] = []
    current: list[str] = []
    for char in text.lower():
        if char.isalnum() or char == "_" or unicodedata.category(char) in {"Mn", "Mc", "Me"}:
            current.append(char)
        elif current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


class FakeEmbedder:
    """Deterministic hashed bag-of-words stand-in for BGE-M3 (normal CI only)."""

    embedder_id = FAKE_EMBEDDER_ID

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            counts = [0.0] * EMBEDDING_DIM
            for token in _tokens(text):
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                bucket = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
                counts[bucket] += 1.0
            norm = math.sqrt(sum(value * value for value in counts)) or 1.0
            vectors.append([value / norm for value in counts])
        return vectors


class BGEM3Embedder:
    """Real BGE-M3 dense embeddings (manual cached workflow / production)."""

    embedder_id = BGE_M3_MODEL_ID

    def __init__(self) -> None:
        from FlagEmbedding import BGEM3FlagModel

        self._model = BGEM3FlagModel(BGE_M3_MODEL_ID, use_fp16=False)

    def embed(self, texts: list[str]) -> list[list[float]]:
        output = self._model.encode(texts, batch_size=8, max_length=512)
        return [[float(value) for value in row] for row in output["dense_vecs"]]


def build_embedder(mode: str) -> Embedder:
    if mode == "bge-m3":
        return BGEM3Embedder()
    return FakeEmbedder()


def note_document(lines: Any) -> str:
    if isinstance(lines, str):
        try:
            lines = json.loads(lines)
        except json.JSONDecodeError:
            return lines
    if not isinstance(lines, list):
        return str(lines)
    parts: list[str] = []
    for item in lines:
        if isinstance(item, dict):
            parts.append(str(item.get("text_en", "")))
            parts.append(str(item.get("text_bn", "")))
        else:
            parts.append(str(item))
    return " ".join(part for part in parts if part.strip())


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in vector) + "]"


def _or_tsquery(query: str) -> str:
    return " | ".join(_tokens(query))


def reciprocal_rank_fusion(
    vector_ids: list[str], keyword_ids: list[str], limit: int = BEST_RESULTS
) -> list[dict[str, Any]]:
    scores: dict[str, float] = {}
    channels: dict[str, set[str]] = {}
    for name, ids in (("vector", vector_ids), ("keyword", keyword_ids)):
        for rank, note_id in enumerate(ids, start=1):
            scores[note_id] = scores.get(note_id, 0.0) + 1.0 / (RRF_K + rank)
            channels.setdefault(note_id, set()).add(name)
    ordered = sorted(scores, key=lambda note_id: (-scores[note_id], note_id))
    return [
        {
            "note_id": note_id,
            "score": round(scores[note_id], 6),
            "channels": sorted(channels[note_id]),
        }
        for note_id in ordered[:limit]
    ]


async def ensure_search_schema(conn: Any) -> None:
    for statement in _SCHEMA:
        await conn.execute(statement)


async def index_confirmed_notes(conn: Any, embedder: Embedder) -> int:
    rows = await conn.fetch(
        "SELECT n.note_id, n.patient_id, n.lines, a.approved_at "
        "FROM referral_notes n "
        "JOIN referral_approvals a ON a.note_id = n.note_id "
        "LEFT JOIN note_search_index i ON i.note_id = n.note_id "
        "WHERE i.note_id IS NULL"
    )
    if rows:
        documents = [note_document(row["lines"]) for row in rows]
        vectors = await asyncio.to_thread(embedder.embed, documents)
        for row, document, vector in zip(rows, documents, vectors, strict=True):
            await conn.execute(
                "INSERT INTO note_search_index "
                "(note_id, patient_id, document, embedding, embedder_id, confirmed_at) "
                "VALUES ($1, $2, $3, $4::vector, $5, $6) ON CONFLICT (note_id) DO NOTHING",
                row["note_id"],
                row["patient_id"],
                document,
                _vector_literal(vector),
                embedder.embedder_id,
                row["approved_at"],
            )
    await conn.execute(
        "DELETE FROM note_search_index AS i WHERE NOT EXISTS ("
        "SELECT 1 FROM referral_notes n "
        "JOIN referral_approvals a ON a.note_id = n.note_id "
        "WHERE n.note_id = i.note_id)"
    )
    return len(rows)


def _iso(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


async def search_confirmed_notes(
    conn: Any,
    person_id: str,
    query: str,
    embedder: Embedder,
    *,
    candidates: int = CANDIDATES_PER_CHANNEL,
    limit: int = BEST_RESULTS,
) -> dict[str, Any]:
    query_vector = (await asyncio.to_thread(embedder.embed, [query]))[0]
    vector_rows = await conn.fetch(
        "SELECT note_id, document, confirmed_at FROM note_search_index "
        "WHERE patient_id = $1 AND embedder_id = $2 "
        "ORDER BY embedding <=> $3::vector LIMIT $4",
        person_id,
        embedder.embedder_id,
        _vector_literal(query_vector),
        candidates,
    )
    tsquery = _or_tsquery(query)
    keyword_rows: list[Any] = []
    if tsquery:
        keyword_rows = await conn.fetch(
            "SELECT note_id, document, confirmed_at FROM note_search_index "
            "WHERE patient_id = $1 AND tsv @@ to_tsquery('simple', $2) "
            "ORDER BY ts_rank(tsv, to_tsquery('simple', $2)) DESC, confirmed_at DESC "
            "LIMIT $3",
            person_id,
            tsquery,
            candidates,
        )
    documents = {str(row["note_id"]): row for row in [*vector_rows, *keyword_rows]}
    fused = reciprocal_rank_fusion(
        [str(row["note_id"]) for row in vector_rows],
        [str(row["note_id"]) for row in keyword_rows],
        limit,
    )
    results = [
        {
            **item,
            "document": documents[item["note_id"]]["document"],
            "confirmed_at": _iso(documents[item["note_id"]]["confirmed_at"]),
        }
        for item in fused
    ]
    return {
        "person_id": person_id,
        "query": query,
        "vector_candidates": len(vector_rows),
        "keyword_candidates": len(keyword_rows),
        "results": results,
    }
