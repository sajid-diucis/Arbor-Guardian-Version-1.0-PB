"""Event explanation HTTP API; the agent starts only after the alert is sent."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
import uvicorn
from common.consent import ConsentStore
from common.model_usage import AnswerCache, TokenUsageRecorder
from explanation_agent import DEFAULT_MEDGEMMA_MODEL, run_event_explanation
from explanation_audit import WormAuditLog
from explanation_store import EventExplanationStore
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from redis.asyncio import Redis


class Settings:
    def __init__(self) -> None:
        self.database_url = os.getenv(
            "DATABASE_URL", "postgresql://arbor:arbor@localhost:5432/arbor"
        )
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.medgemma_base_url = os.getenv("MEDGEMMA_BASE_URL", "")
        self.medgemma_model = os.getenv("MEDGEMMA_MODEL", DEFAULT_MEDGEMMA_MODEL)
        self.audit_log_path = os.getenv("AUDIT_LOG_PATH", "data/event_explanation_audit.jsonl")
        self.answer_cache_ttl_s = int(os.getenv("ANSWER_CACHE_TTL_S", "86400"))


settings = Settings()
pool: asyncpg.Pool | None = None
store: EventExplanationStore | None = None
consent: ConsentStore | None = None
audit: WormAuditLog | None = None
redis_client: Redis | None = None


def get_store() -> EventExplanationStore:
    if store is None:
        raise RuntimeError("store is not initialised")
    return store


@asynccontextmanager
async def lifespan(_app: FastAPI) -> Any:
    global pool, store, consent, audit, redis_client
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    store = EventExplanationStore(pool)
    await store.ensure_schema()
    redis_client = Redis.from_url(settings.redis_url)
    consent = ConsentStore(redis_client, pool)
    audit = WormAuditLog(settings.audit_log_path)
    try:
        yield
    finally:
        if redis_client is not None:
            await redis_client.aclose()
        if pool is not None:
            await pool.close()


app = FastAPI(title="Arbor Guardian Event Explanation", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/explanations")
async def create_explanation(request: Request) -> JSONResponse:
    body = await request.json()
    incident_id = str(body.get("incident_id", "")).strip()
    if not incident_id:
        raise HTTPException(status_code=422, detail="incident_id is required")
    if store is None or consent is None or audit is None:
        raise HTTPException(status_code=503, detail="service is not ready")
    result = await run_event_explanation(
        incident_id,
        store=store,
        consent=consent,
        audit=audit,
        medgemma_base_url=settings.medgemma_base_url,
        medgemma_model=settings.medgemma_model,
        usage=TokenUsageRecorder(),
        cache=AnswerCache(redis_client, ttl_s=settings.answer_cache_ttl_s),
    )
    if result.get("status") != "published":
        return JSONResponse(
            {
                "status": result.get("status", "blocked"),
                "block_reason": result.get("block_reason", "unknown"),
                "incident_id": incident_id,
            },
            status_code=409,
        )
    return JSONResponse(result["explanation"])


@app.get("/api/v1/explanations/{explanation_id}")
async def get_explanation(explanation_id: str) -> JSONResponse:
    record = await get_store().get_explanation(explanation_id)
    if record is None:
        raise HTTPException(status_code=404, detail="explanation not found")
    return JSONResponse(record)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8002")))  # noqa: S104
