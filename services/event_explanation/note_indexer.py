"""Indexes confirmed referral notes for hybrid search (pgvector + keyword)."""

from __future__ import annotations

import asyncio
import os

import asyncpg
from note_search import build_embedder, ensure_search_schema, index_confirmed_notes


async def run() -> None:
    database_url = os.getenv(
        "DATABASE_URL", "postgresql://arbor:arbor@localhost:5432/arbor"
    )
    embedder = build_embedder(os.getenv("EMBEDDER_MODE", "fake"))
    poll_s = float(os.getenv("INDEX_POLL_SECONDS", "2"))
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
    try:
        async with pool.acquire() as conn:
            await ensure_search_schema(conn)
        while True:
            try:
                async with pool.acquire() as conn:
                    indexed = await index_confirmed_notes(conn, embedder)
                if indexed:
                    print(
                        f"NOTE_INDEXED {indexed} embedder={embedder.embedder_id}",
                        flush=True,
                    )
            except asyncpg.UndefinedTableError:
                pass
            await asyncio.sleep(poll_s)
    finally:
        await pool.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
