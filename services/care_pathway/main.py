"""Intake, fixed-rule triage, referral note, approval, FHIR export, outcome."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiomqtt
import asyncpg
import uvicorn
from danger import DANGER_SIGNS, DISCLAIMER, evaluate_danger_signs, normalize_answer
from daytime_report import CONFIRMATION_STATUS, build_pipeline, run_voice_report
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fhir_util import build_fhir_bundle
from note import build_referral_lines, drop_unrecorded_observed, explanation_note_lines
from store import CarePathwayStore

log = logging.getLogger("care_pathway")

CALL_999 = "Phone 999 now"
DEFAULT_CLINICS = "local-test-clinic"

MQTT_SUBSCRIPTIONS = (
    "v1/+/+/telemetry/canonical",
    "v1/+/+/safety/classified",
    "v1/+/+/events/acute",
    "v1/+/+/safety/p2_check_answer",
)


def is_telemetry_topic(topic: str) -> bool:
    return topic.endswith("/telemetry/canonical")


class Settings:
    def __init__(self) -> None:
        self.database_url = os.getenv(
            "DATABASE_URL", "postgresql://arbor:arbor@localhost:5432/arbor"
        )
        self.mqtt_host = os.getenv("MQTT_HOST", "")
        self.mqtt_port = int(os.getenv("MQTT_PORT", "1883"))
        self.approved_clinics = {
            item.strip()
            for item in os.getenv("APPROVED_CLINICS", DEFAULT_CLINICS).split(",")
            if item.strip()
        }
        self.clinic_outbox_dir = Path(os.getenv("CLINIC_OUTBOX_DIR", "data/clinic_outbox"))


settings = Settings()
pool: asyncpg.Pool | None = None
store: CarePathwayStore | None = None
mqtt_task: asyncio.Task[Any] | None = None
voice_pipeline: Any = None


def get_store() -> CarePathwayStore:
    if store is None:
        raise RuntimeError("store is not initialised")
    return store


def get_voice_pipeline() -> Any:
    global voice_pipeline
    if voice_pipeline is None:
        voice_pipeline = build_pipeline()
    return voice_pipeline


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _coerce_ts(value: object) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            return datetime.now(UTC)
    return datetime.now(UTC)


def _topic_identity(topic: str) -> tuple[str, str]:
    parts = [part for part in topic.split("/") if part]
    if len(parts) >= 3 and parts[0] == "v1":
        return parts[1], parts[2]
    return "", ""


async def record_telemetry_message(
    store_: CarePathwayStore, topic: str, payload: dict[str, Any]
) -> None:
    tenant_id, topic_patient = _topic_identity(topic)
    patient_id = topic_patient or str(payload.get("patient_id") or "")
    device_id = str(payload.get("device_id") or "")
    if not patient_id or not device_id:
        return
    stored_payload = dict(payload)
    if tenant_id:
        stored_payload["tenant_id"] = tenant_id
    await store_.pool.execute(
        """
        INSERT INTO telemetry_epochs (
            patient_id, device_id, epoch_ts, restlessness, temp_c, t_i95_min, seq_no, payload
        ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
        ON CONFLICT (device_id, epoch_ts) DO UPDATE SET
            restlessness = EXCLUDED.restlessness,
            temp_c = EXCLUDED.temp_c,
            t_i95_min = EXCLUDED.t_i95_min,
            seq_no = EXCLUDED.seq_no,
            payload = EXCLUDED.payload
        """,
        patient_id,
        device_id,
        _utc_now(),
        float(payload.get("restlessness_idx", 0.0)),
        float(payload.get("temp_c", 0.0)),
        float(payload.get("t_i95_min", 15.0)),
        int(payload.get("seq_no", 0)),
        json.dumps(stored_payload, ensure_ascii=False),
    )


async def record_classified_message(
    store_: CarePathwayStore, topic: str, payload: dict[str, Any]
) -> None:
    parts = [part for part in topic.split("/") if part]
    tenant_id, topic_patient = _topic_identity(topic)
    patient_id = topic_patient or payload.get("patient_id")
    event_id = payload.get("event_id") or payload.get("incident_id")
    if not event_id or not patient_id:
        return
    kind = str(payload.get("code", parts[-1] if parts else "classified"))
    if "bed_present" in payload:
        source = "bed"
    elif "wristband_sos" in payload or "sos" in str(payload.get("code", "")).lower():
        source = "wristband"
    else:
        source = "gateway"
    event_payload: dict[str, Any] = {"severity": payload.get("severity", "P4"), **payload}
    if tenant_id:
        event_payload["tenant_id"] = tenant_id
    await store_.record_event(
        event_id=str(event_id),
        patient_id=str(patient_id),
        occurred_at=_coerce_ts(payload.get("device_ts")),
        source=str(payload.get("source", source)),
        kind=kind,
        payload=event_payload,
    )


async def mqtt_recorder() -> None:
    if not settings.mqtt_host:
        return
    while True:
        try:
            async with aiomqtt.Client(
                hostname=settings.mqtt_host, port=settings.mqtt_port
            ) as client:
                for subscription in MQTT_SUBSCRIPTIONS:
                    await client.subscribe(subscription)
                async for message in client.messages:
                    try:
                        payload = json.loads(message.payload.decode("utf-8"))
                    except Exception:
                        log.debug("skipping unparseable mqtt message")
                        continue
                    current = get_store()
                    if is_telemetry_topic(message.topic.value):
                        await record_telemetry_message(current, str(message.topic), payload)
                    else:
                        await record_classified_message(current, str(message.topic), payload)
        except Exception:
            log.exception("mqtt recorder restart after error")
            await asyncio.sleep(2.0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global pool, store, mqtt_task
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    store = CarePathwayStore(pool)
    await store.ensure_schema()
    if settings.mqtt_host:
        mqtt_task = asyncio.create_task(mqtt_recorder())
    try:
        yield
    finally:
        if mqtt_task is not None:
            mqtt_task.cancel()
        if pool is not None:
            await pool.close()


app = FastAPI(title="Arbor Guardian Care Pathway", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/danger-signs")
async def danger_sign_list() -> dict[str, Any]:
    return {
        "disclaimer": DISCLAIMER,
        "signs": [
            {"key": s.key, "label_en": s.label_en, "label_bn": s.label_bn} for s in DANGER_SIGNS
        ],
    }


@app.post("/api/v1/danger-signs")
async def danger_sign_report(request: Request) -> JSONResponse:
    body = await request.json()
    patient_id = str(body.get("patient_id", ""))
    if not patient_id:
        raise HTTPException(status_code=422, detail="patient_id is required")
    answers = body.get("answers", {})
    daytime_report_id = body.get("daytime_report_id")
    confirmation_status: str | None = None
    if daytime_report_id:
        report = await get_store().get_daytime_report(str(daytime_report_id))
        if report is None or str(report.get("patient_id")) != patient_id:
            raise HTTPException(
                status_code=422, detail="daytime report not found for this patient"
            )
        confirmation_status = str(report.get("status"))
        # The list may only use a confirmed text; anything else is "not sure".
        if confirmation_status != "CONFIRMED":
            answers = {sign.key: "not sure" for sign in DANGER_SIGNS}
    result, answers = evaluate_danger_signs(answers)
    record = await get_store().create_danger_report(
        patient_id,
        answers,
        result,
        daytime_report_id=str(daytime_report_id) if daytime_report_id else None,
        confirmation_status=confirmation_status,
    )
    return JSONResponse({**record, "result": result, "disclaimer": DISCLAIMER})


@app.post("/api/v1/daytime-report/voice")
async def daytime_report_voice(request: Request) -> JSONResponse:
    body = await request.json()
    patient_id = str(body.get("patient_id", ""))
    audio_base64 = str(body.get("audio_base64", ""))
    if not patient_id or not audio_base64:
        raise HTTPException(
            status_code=422, detail="patient_id and audio_base64 are required"
        )
    try:
        result = await run_voice_report(
            get_voice_pipeline(),
            get_store(),
            patient_id=patient_id,
            audio_base64=audio_base64,
            privacy_paused=bool(body.get("privacy_paused", False)),
            locale_hint=str(body.get("locale_hint", "bn")),
            dialect_hint=str(body.get("dialect_hint", "unknown")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return JSONResponse(result)


@app.post("/api/v1/daytime-report/{report_id}/confirm")
async def daytime_report_confirm(report_id: str, request: Request) -> JSONResponse:
    body = await request.json()
    report = await get_store().get_daytime_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="daytime report not found")
    confirmation = normalize_answer(body.get("confirmation", ""))
    status = CONFIRMATION_STATUS[confirmation]
    await get_store().set_daytime_report_status(report_id, status)
    return JSONResponse(
        {"report_id": report_id, "status": status, "confirmation": confirmation}
    )


@app.post("/api/v1/intake")
async def intake(request: Request) -> JSONResponse:
    body = await request.json()
    required = ("tenant_id", "patient_id", "name", "language")
    if any(str(body.get(key, "")).strip() == "" for key in required):
        raise HTTPException(
            status_code=422, detail="tenant_id, patient_id, name and language are required"
        )
    if "age_years" not in body:
        raise HTTPException(status_code=422, detail="age_years is required")
    record = await get_store().create_intake(body)
    return JSONResponse(record)


@app.post("/api/v1/levels")
async def level(request: Request) -> JSONResponse:
    body = await request.json()
    patient_id = str(body.get("patient_id", ""))
    severity = str(body.get("severity", "")).upper()
    incident_id = body.get("incident_id")
    if not patient_id or severity not in {"P1", "P2", "P3", "P4"}:
        raise HTTPException(status_code=422, detail="patient_id and a P1-P4 severity are required")
    if incident_id and not severity:
        incident = await get_store().get_incident(str(incident_id))
        severity = (incident or {}).get("severity", severity)
    record = await get_store().create_level(
        patient_id, severity, str(body.get("rule_set", "")), incident_id
    )
    return JSONResponse(record)


@app.post("/api/v1/referral-notes")
async def referral_note(request: Request) -> JSONResponse:
    body = await request.json()
    patient_id = str(body.get("patient_id", ""))
    intake_id = body.get("intake_id")
    incident_id = body.get("incident_id")
    if not patient_id:
        raise HTTPException(status_code=422, detail="patient_id is required")
    intake = await get_store().get_intake(str(intake_id)) if intake_id else None
    incident = await get_store().get_incident(str(incident_id)) if incident_id else None
    events = await get_store().list_records(patient_id)
    level = await get_store().latest_level(patient_id)
    lines = build_referral_lines(
        intake=intake
        or {
            "intake_id": None,
            "name": None,
            "age_years": None,
            "language": None,
            "contacts": [],
            "conditions_text": None,
            "allergies_text": None,
            "family_question": None,
        },
        incident=incident,
        records=events,
        level=level,
    )
    explanation = await get_store().latest_explanation(
        patient_id, str(incident_id) if incident_id else None
    )
    lines.extend(explanation_note_lines(explanation))
    lines = drop_unrecorded_observed(lines)
    consent = await get_store().consent_status(patient_id)
    record = await get_store().create_referral_note(
        patient_id=patient_id,
        incident_id=str(incident_id) if incident_id else None,
        intake_id=str(intake_id) if intake_id else None,
        writer=str(body.get("writer", "fixed_template")),
        lines=lines,
        consent_status=consent,
    )
    return JSONResponse(record)


@app.post("/api/v1/referral-notes/{note_id}/approve")
async def approve_note(note_id: str, request: Request) -> JSONResponse:
    body = await request.json()
    approved_by = str(body.get("approved_by", "")).strip()
    if not approved_by:
        raise HTTPException(status_code=422, detail="approved_by is required")
    approval = await get_store().approve_note(note_id, approved_by)
    if approval is None:
        raise HTTPException(status_code=404, detail="note not found")
    return JSONResponse(approval)


@app.post("/api/v1/referral-notes/{note_id}/send")
async def send_note(note_id: str) -> JSONResponse:
    note = await get_store().get_note(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="note not found")
    approval = await get_store().get_approval(note_id)
    if approval is None:
        raise HTTPException(status_code=409, detail="note has not been approved")

    consent = await get_store().consent_status(str(note["patient_id"]))
    if consent == "REVOKED":
        raise HTTPException(status_code=409, detail="consent is revoked")

    intake = await get_store().get_intake(str(note["intake_id"])) if note["intake_id"] else None
    clinic = str((intake or {}).get("preferred_clinic", "")).strip() or "local-test-clinic"
    if clinic not in settings.approved_clinics:
        raise HTTPException(status_code=409, detail=f"clinic {clinic} is not approved")

    referral_text = "\n".join(
        f"{line['text_en']} / {line['text_bn']}" for line in json.loads(str(note["lines"]))
    )
    bundle = build_fhir_bundle(
        note_id=note_id,
        patient_id=str(note["patient_id"]),
        patient_name=str((intake or {}).get("name") or note["patient_id"]),
        approved_by=str(approval["approved_by"]),
        approved_at=approval["approved_at"],
        incident=None,
        referral_text=referral_text,
    )
    clinic_dir = settings.clinic_outbox_dir / clinic
    clinic_dir.mkdir(parents=True, exist_ok=True)
    out_path = clinic_dir / f"{note_id}.json"
    out_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return JSONResponse(
        {"fhir_path": str(out_path), "clinic": clinic, "note_id": note_id, "fhir": bundle}
    )


@app.get("/api/v1/reminders/due")
async def due_reminders(due_minutes: int = 60) -> JSONResponse:
    rows = await get_store().due_intakes(due_minutes)
    return JSONResponse(rows)


@app.post("/api/v1/outcomes")
async def outcome(request: Request) -> JSONResponse:
    body = await request.json()
    patient_id = str(body.get("patient_id", ""))
    if not patient_id:
        raise HTTPException(status_code=422, detail="patient_id is required")
    record = await get_store().create_outcome(
        patient_id=patient_id,
        incident_id=body.get("incident_id"),
        visit_occurred=body.get("visit_occurred"),
        follow_up_needed=str(body.get("follow_up_needed", "")),
    )
    return JSONResponse(record)


@app.post("/internal/events")
async def internal_event(request: Request) -> JSONResponse:
    body = await request.json()
    required = ("event_id", "patient_id")
    if any(str(body.get(key, "")).strip() == "" for key in required):
        raise HTTPException(status_code=422, detail="event_id and patient_id are required")
    record = await get_store().record_event(
        event_id=str(body["event_id"]),
        patient_id=str(body["patient_id"]),
        occurred_at=_coerce_ts(body.get("occurred_at")),
        source=str(body.get("source", "manual")),
        kind=str(body.get("kind", "event")),
        payload=body.get("payload", {}),
    )
    return JSONResponse(record)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8001")))  # noqa: S104
