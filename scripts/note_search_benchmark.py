#!/usr/bin/env python3
"""Measure top-4 hits for confirmed-note search on a made-up Bangla + English set.

Normal CI runs this with the small fake embedder; the manual cached workflow
runs it with real BGE-M3. Writes reports/note_search_benchmark.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import asyncpg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "event_explanation"))

from crypto_shredding import erase_patient_dek  # noqa: E402
from note_search import (  # noqa: E402
    build_embedder,
    ensure_search_schema,
    index_confirmed_notes,
    search_confirmed_notes,
)

REPORT = Path("reports/note_search_benchmark.json")
PERSON = "p1"
OTHER_PERSON = "p2"

_CARE_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS referral_notes (
        note_id UUID PRIMARY KEY,
        patient_id TEXT NOT NULL,
        incident_id TEXT,
        intake_id UUID,
        writer TEXT NOT NULL,
        lines JSONB NOT NULL,
        consent_status TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS referral_approvals (
        note_id UUID PRIMARY KEY REFERENCES referral_notes(note_id),
        approved_by TEXT NOT NULL,
        approved_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS patient_dek (
        patient_id TEXT PRIMARY KEY,
        dek_id TEXT NOT NULL,
        dek_ciphertext BYTEA NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """,
)

NOTES: list[tuple[str, str, str, str]] = [
    (
        "bn_bathroom",
        PERSON,
        "রাত তিনটায় বিছানা ছেড়ে বাথরুমে গিয়েছিলেন; পরিবার সাড়া দিয়েছে।",
        "Night bathroom trip at three; family responded.",
    ),
    (
        "bn_stick",
        PERSON,
        "সকালে হাঁটার লাঠি নিয়ে বারান্দায় হেঁটেছেন; কোনো পতন হয়নি।",
        "Morning balcony walk with a walking stick; no fall.",
    ),
    (
        "bn_fever",
        PERSON,
        "জ্বর কমেছে; পরিবারকে জানানো হয়েছে।",
        "Fever went down; family informed.",
    ),
    (
        "bn_sleep",
        PERSON,
        "রাতে ঘুম ভালো ছিল; সকালে উঠেছেন।",
        "Slept well at night; got up in the morning.",
    ),
    (
        "bn_meal",
        PERSON,
        "দুপুরে খাবার খেয়েছেন; পানি পান করেছেন।",
        "Ate lunch and drank water.",
    ),
    (
        "en_bedexit",
        PERSON,
        "রাতে বিছানা ছেড়েছিলেন; পরিবার পাঁচ মিনিটে উত্তর দিয়েছে।",
        "Night bed exit followed by a family reply within five minutes.",
    ),
    (
        "en_garden",
        PERSON,
        "বিকালে বাগানে কাজ; মাথা ঘোরা হয়নি।",
        "Afternoon gardening with gloves; no dizziness reported.",
    ),
    (
        "en_fever",
        PERSON,
        "বিশ্রামের পর জ্বর কমেছে; পরিবারকে জানানো হয়েছে।",
        "Fever went down after rest; family informed.",
    ),
    (
        "en_meal",
        PERSON,
        "দুপুরে খাবার ও পানি পান।",
        "Ate lunch and drank water at noon.",
    ),
    (
        "en_visit",
        PERSON,
        "ক্লিনিকে যাওয়া নিশ্চিত; নার্স রেফারেল নোট অনুমোদন করেছেন।",
        "Clinic visit confirmed; nurse approved the referral note.",
    ),
    (
        "decoy_bathroom",
        OTHER_PERSON,
        "রাত তিনটায় বিছানা ছেড়ে বাথরুমে গিয়েছিলেন; পরিবার সাড়া দিয়েছে।",
        "Night bathroom trip at three; family responded.",
    ),
]

QUERIES: list[tuple[str, str]] = [
    ("বাথরুমে যাওয়া", "bn_bathroom"),
    ("হাঁটার লাঠি", "bn_stick"),
    ("জ্বর কমা", "bn_fever"),
    ("bed exit", "en_bedexit"),
    ("fever", "en_fever"),
    ("gardening gloves", "en_garden"),
]


def note_id(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"arbor-note-search-benchmark:{key}"))


async def seed_confirmed_notes(conn: asyncpg.Connection) -> None:
    for statement in _CARE_SCHEMA:
        await conn.execute(statement)
    for key, patient, bangla, english in NOTES:
        lines = [
            {"record_id": f"bench-{key}", "fact_type": "OBSERVED",
             "text_en": english, "text_bn": bangla}
        ]
        await conn.execute(
            "INSERT INTO referral_notes (note_id, patient_id, writer, lines, consent_status) "
            "VALUES ($1, $2, 'benchmark', $3, 'ACTIVE') ON CONFLICT (note_id) DO NOTHING",
            note_id(key),
            patient,
            json.dumps(lines, ensure_ascii=False),
        )
        await conn.execute(
            "INSERT INTO referral_approvals (note_id, approved_by) "
            "VALUES ($1, 'simulated-nurse') ON CONFLICT (note_id) DO NOTHING",
            note_id(key),
        )


async def mcp_search(mcp_url: str, query: str) -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async with streamablehttp_client(mcp_url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool("search_confirmed_notes", {"query": query})
    return json.loads(result.content[0].text)


async def run(args: argparse.Namespace) -> dict[str, Any]:
    embedder = build_embedder(args.embedder)
    conn = await asyncpg.connect(args.database_url)
    try:
        await seed_confirmed_notes(conn)
        await ensure_search_schema(conn)
        await index_confirmed_notes(conn, embedder)

        person_ids = {note_id(key) for key, patient, _, _ in NOTES if patient == PERSON}
        decoy_id = note_id("decoy_bathroom")
        per_query: list[dict[str, Any]] = []
        hits = 0
        seen_ids: set[str] = set()
        for query, target in QUERIES:
            result = await search_confirmed_notes(conn, PERSON, query, embedder)
            top4 = [item["note_id"] for item in result["results"]]
            hit = note_id(target) in top4
            hits += int(hit)
            seen_ids.update(top4)
            per_query.append(
                {"query": query, "target": target, "hit": hit, "top4": top4}
            )

        mcp_checked = False
        if args.mcp_url:
            mcp_result = await mcp_search(args.mcp_url, QUERIES[0][0])
            mcp_ids = [item["note_id"] for item in mcp_result["results"]]
            if mcp_result["person_id"] != PERSON or not mcp_ids:
                raise SystemExit("MCP search did not return the fixed person's notes")
            seen_ids.update(mcp_ids)
            mcp_checked = True

        owners = await conn.fetch(
            "SELECT note_id::text AS note_id, patient_id FROM referral_notes "
            "WHERE note_id::text = ANY($1)",
            sorted(seen_ids),
        )
        owner_map = {row["note_id"]: row["patient_id"] for row in owners}
        isolation = all(owner_map.get(item) == PERSON for item in seen_ids)
        isolation = isolation and decoy_id not in seen_ids
        if not isolation:
            raise SystemExit("search returned another person's notes")

        await erase_patient_dek(conn, OTHER_PERSON)
        remaining_other = await conn.fetchval(
            "SELECT count(*) FROM note_search_index WHERE patient_id = $1", OTHER_PERSON
        )
        remaining_person = await conn.fetchval(
            "SELECT count(*) FROM note_search_index WHERE patient_id = $1", PERSON
        )
        erasure_ok = remaining_other == 0 and remaining_person >= len(person_ids)
        after_erase = await search_confirmed_notes(conn, PERSON, QUERIES[0][0], embedder)
        erasure_ok = erasure_ok and decoy_id not in [
            item["note_id"] for item in after_erase["results"]
        ]

        return {
            "simulated": True,
            "embedder": embedder.embedder_id,
            "notes_indexed": remaining_person,
            "queries": len(QUERIES),
            "hits_at_4": hits,
            "hit_rate": hits / len(QUERIES),
            "per_query": per_query,
            "person_isolation": isolation,
            "erasure_removed_search_records": erasure_ok,
            "mcp_checked": mcp_checked,
            "decoy_note_id": decoy_id,
        }
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--embedder", choices=["fake", "bge-m3"], default="fake")
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/arbor"),
    )
    parser.add_argument("--mcp-url", default=os.getenv("INCIDENT_EVIDENCE_MCP_URL", ""))
    parser.add_argument("--min-hits", type=int, default=5)
    args = parser.parse_args()
    report = asyncio.run(run(args))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"top-4 hits: {report['hits_at_4']}/{report['queries']} "
        f"(embedder={report['embedder']}, isolation={report['person_isolation']}, "
        f"erasure={report['erasure_removed_search_records']}, mcp={report['mcp_checked']})"
    )
    if report["hits_at_4"] < args.min_hits:
        raise SystemExit(f"top-4 hits below threshold: {report['hits_at_4']} < {args.min_hits}")
    if not report["person_isolation"]:
        raise SystemExit("search returned another person's notes")
    if not report["erasure_removed_search_records"]:
        raise SystemExit("erasure did not remove search records")


if __name__ == "__main__":
    main()
