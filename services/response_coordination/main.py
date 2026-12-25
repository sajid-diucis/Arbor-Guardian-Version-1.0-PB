"""Response Coordination service: starts right after an alert, loops until a person closes it."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Any

import aiomqtt
import asyncpg
import uvicorn
from agent import MockNotifier, MqttNotifier, ResponseCoordinator
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from response_store import ResponseStore
from rules import classify_reply

log = logging.getLogger("response_coordination")

TICK_S = float(os.getenv("RESPONSE_TICK_S", "2.0"))
ACUTE_SEVERITIES = {"P1", "P2"}


def _jsonable(payload: Any) -> Any:
    return json.loads(json.dumps(payload, default=str))


def register_routes(app: FastAPI) -> None:
    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "response_coordination"}

    @app.post("/api/v1/response/incident")
    async def open_incident(request: Request) -> JSONResponse:
        body = await request.json()
        event_id = str(body.get("event_id", "")).strip()
        if not event_id:
            raise HTTPException(status_code=422, detail="event_id is required")
        incident = await app.state.store.open_incident(
            event_id,
            str(body.get("tenant_id", "t")),
            str(body.get("patient_id", "")),
            str(body.get("severity", "P1")),
        )
        await run_once(app, event_id)
        return JSONResponse(_jsonable(incident))

    @app.post("/api/v1/response/reply")
    async def reply(request: Request) -> JSONResponse:
        body = await request.json()
        event_id = str(body.get("event_id", "")).strip()
        text = str(body.get("text", ""))
        if not event_id:
            raise HTTPException(status_code=422, detail="event_id is required")
        record = await app.state.store.add_reply(
            event_id,
            str(body.get("sender", "")),
            str(body.get("role", "contact")),
            text,
            str(body.get("intent", "")) or classify_reply(text),
        )
        await run_once(app, event_id)
        return JSONResponse(_jsonable(record))

    @app.post("/api/v1/response/close")
    async def close(request: Request) -> JSONResponse:
        body = await request.json()
        event_id = str(body.get("event_id", "")).strip()
        closed_by = str(body.get("closed_by", "")).strip()
        if not event_id or not closed_by:
            raise HTTPException(status_code=422, detail="event_id and closed_by are required")
        await app.state.store.add_reply(event_id, closed_by, "human", "close", "CLOSE")
        await run_once(app, event_id)
        incident = await app.state.store.get_incident(event_id)
        return JSONResponse(_jsonable(incident or {}))

    @app.get("/api/v1/response/status/{event_id}")
    async def status(event_id: str) -> JSONResponse:
        incident = await app.state.store.get_incident(event_id)
        if incident is None:
            raise HTTPException(status_code=404, detail="incident not found")
        actions = await app.state.store.actions(event_id)
        pending = await app.state.store.pending_replies(event_id)
        return JSONResponse(
            _jsonable({"incident": incident, "actions": actions, "pending_replies": pending})
        )

    @app.get("/api/v1/response/contacts/{patient_id}")
    async def contacts(patient_id: str) -> JSONResponse:
        rows = await app.state.store.approved_contacts(patient_id)
        return JSONResponse(_jsonable(rows))


async def run_once(app: FastAPI, event_id: str) -> None:
    lock = app.state.locks.setdefault(event_id, asyncio.Lock())
    async with lock:
        coordinator: ResponseCoordinator = app.state.coordinator
        await coordinator.run_incident(event_id, max_cycles=2)


async def handle_message(app: FastAPI, topic: str, payload: dict[str, Any]) -> None:
    parts = [part for part in topic.split("/") if part]
    if len(parts) < 3:
        return
    tenant, patient = parts[1], parts[2]
    store = app.state.store
    if topic.endswith("/safety/classified"):
        severity = str(payload.get("severity", "")).upper()
        event_id = str(payload.get("event_id", ""))
        if severity in ACUTE_SEVERITIES and event_id:
            await store.open_incident(event_id, tenant, patient, severity)
            await run_once(app, event_id)
    elif topic.endswith("/safety/incident_ack"):
        event_id = str(payload.get("event_id", ""))
        if event_id:
            await store.add_reply(
                event_id, str(payload.get("responder", "")), "contact", "1", "ACK"
            )
            await run_once(app, event_id)
    elif topic.endswith("/response/reply"):
        event_id = str(payload.get("event_id", ""))
        if event_id:
            text = str(payload.get("text", ""))
            await store.add_reply(
                event_id,
                str(payload.get("sender", "")),
                str(payload.get("role", "contact")),
                text,
                classify_reply(text),
            )
            await run_once(app, event_id)
    elif topic.endswith("/response/close"):
        event_id = str(payload.get("event_id", ""))
        closed_by = str(payload.get("closed_by", ""))
        if event_id and closed_by:
            await store.add_reply(event_id, closed_by, "human", "close", "CLOSE")
            await run_once(app, event_id)


async def mqtt_loop(app: FastAPI) -> None:
    host = os.getenv("MQTT_HOST", "")
    if not host:
        return
    port = int(os.getenv("MQTT_PORT", "1883"))
    topics = [
        "v1/+/+/safety/classified",
        "v1/+/+/safety/incident_ack",
        "v1/+/+/response/reply",
        "v1/+/+/response/close",
    ]
    while True:
        try:
            async with aiomqtt.Client(hostname=host, port=port) as client:
                app.state.notifier = MqttNotifier(client, mock=MockNotifier())
                app.state.coordinator = ResponseCoordinator(app.state.store, app.state.notifier)
                for topic in topics:
                    await client.subscribe(topic, qos=1)
                async for message in client.messages:
                    try:
                        payload = json.loads(message.payload.decode("utf-8"))
                    except json.JSONDecodeError:
                        continue
                    try:
                        await handle_message(app, str(message.topic), payload)
                    except Exception:
                        log.exception("response coordination message failed")
        except Exception:
            log.warning("MQTT disconnected; retrying in 2s")
            await asyncio.sleep(2.0)


async def runner(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(TICK_S)
        try:
            for incident in await app.state.store.open_incidents():
                await run_once(app, incident["event_id"])
        except Exception:
            log.exception("response coordination tick failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    database_url = os.getenv(
        "DATABASE_URL", "postgresql://arbor:arbor@localhost:5432/arbor"
    )
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    store = ResponseStore(pool)
    await store.ensure_schema()
    app.state.store = store
    app.state.notifier = MockNotifier()
    app.state.coordinator = ResponseCoordinator(store, app.state.notifier)
    app.state.locks = {}
    tasks = [asyncio.create_task(mqtt_loop(app)), asyncio.create_task(runner(app))]
    yield
    for task in tasks:
        task.cancel()
    await pool.close()


app = FastAPI(title="Arbor Guardian Response Coordination", lifespan=lifespan)
register_routes(app)


def build_test_app(store: Any, notifier: Any) -> FastAPI:
    test_app = FastAPI()
    test_app.state.store = store
    test_app.state.notifier = notifier
    test_app.state.coordinator = ResponseCoordinator(store, notifier)
    test_app.state.locks = {}
    register_routes(test_app)
    return test_app


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8004")))  # noqa: S104
