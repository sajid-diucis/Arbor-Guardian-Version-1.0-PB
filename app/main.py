from __future__ import annotations

import base64
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from redis.asyncio import Redis

from app import __version__
from app.alerting import AlertDispatcher
from app.audit import WormAuditLog
from app.cloud_gate import CloudSafetyGate
from app.config import get_settings
from app.consent import ConsentManager
from app.llm import ARTICLE_50_LABEL, CriticalPathViolation, summarize_wellness
from app.local_gate import LocalSafetyGate
from app.models import ConsentRecord, SafetyDecision, Severity, TelemetryEvent
from app.policy import GatePolicy
from services.common.model_usage import AnswerCache, TokenUsageRecorder


class GrantRequest(BaseModel):
    user_id: str
    profiling_opt_out: bool = False


class RevokeRequest(BaseModel):
    user_id: str


class SummaryRequest(BaseModel):
    event_id: str
    device_id: str
    occurred_at: str
    severity: Severity
    event_type: str
    session_mode: str
    bed_present: bool


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    policy = GatePolicy(
        expected_hash=settings.safety_policy_hash,
        public_key_pem=(
            base64.b64decode(settings.safety_policy_public_key_pem_b64).decode("utf-8")
            if settings.safety_policy_public_key_pem_b64
            else None
        ),
        signature_hex=settings.safety_policy_signature_hex,
        require_signature=settings.safety_policy_require_signature,
    )
    policy.enforce()
    audit = WormAuditLog(settings.audit_log_path)
    dispatcher = AlertDispatcher(
        account_sid=settings.twilio_account_sid,
        auth_token=settings.twilio_auth_token,
        from_number=settings.twilio_from_number,
        to_number=settings.alert_to_number,
    )
    app.state.settings = settings
    app.state.policy = policy
    app.state.audit = audit
    app.state.dispatcher = dispatcher
    app.state.local_gate = LocalSafetyGate(policy, wan_timeout_s=settings.wan_timeout_s)
    app.state.cloud_gate = CloudSafetyGate(policy, audit, dispatcher)
    app.state.consent = ConsentManager(settings.profiling_consent_max_revocation_latency_s)
    redis_client = Redis.from_url(settings.redis_url)
    app.state.answer_cache = AnswerCache(redis_client)
    yield
    await redis_client.aclose()


app = FastAPI(title="Arbor Guardian", version=__version__, lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "policy_hash": app.state.policy.computed_hash}


@app.post("/v3/events/evaluate", response_model=SafetyDecision)
async def evaluate_event(event: TelemetryEvent) -> SafetyDecision:
    decision = app.state.local_gate.classify(event)
    sync_url = "http://127.0.0.1:8000/v3/cloud/sync"
    return await app.state.local_gate.dispatch_to_cloud(event, sync_url, decision)


@app.post("/v3/cloud/sync")
async def cloud_sync(event: TelemetryEvent):
    return await app.state.cloud_gate.on_sync(event)


@app.post("/v3/summarize", response_model=dict[str, str])
async def summarize(request: SummaryRequest) -> JSONResponse:
    event = TelemetryEvent(
        event_id=request.event_id,
        device_id=request.device_id,
        occurred_at=request.occurred_at,
        severity=request.severity,
        event_type=request.event_type,
        session_mode=request.session_mode,
        bed_present=request.bed_present,
    )
    try:
        summary = await summarize_wellness(
            event,
            vllm_base_url=app.state.settings.vllm_base_url,
            model=app.state.settings.vllm_model,
            usage=TokenUsageRecorder(),
            cache=app.state.answer_cache,
        )
    except CriticalPathViolation as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return JSONResponse(
        content={"summary": summary, "disclosure": ARTICLE_50_LABEL},
        headers={"X-EU-AI-Act-Article-50-Disclosure": "AI-generated content"},
    )


@app.post("/v3/consent/grant", response_model=ConsentRecord)
async def grant_consent(request: GrantRequest) -> ConsentRecord:
    return app.state.consent.grant(request.user_id, request.profiling_opt_out)


@app.post("/v3/consent/revoke", response_model=ConsentRecord)
async def revoke_consent(request: RevokeRequest) -> ConsentRecord:
    try:
        return app.state.consent.revoke(request.user_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="consent record not found") from exc


@app.get("/v3/consent/{user_id}", response_model=ConsentRecord)
async def get_consent(user_id: str) -> ConsentRecord:
    record = app.state.consent.get(user_id)
    if record is None:
        raise HTTPException(status_code=404, detail="consent record not found")
    return record
