"""The Event Explanation Agent is triggered after a P1/P2 alert is sent."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

CLOUD = Path(__file__).resolve().parents[1] / "services" / "cloud_fast_track"
sys.path.insert(0, str(CLOUD))

import actuation_worker as worker_module  # noqa: E402
from actuation_worker import ActuationWorker, MockTelecomAdapter  # noqa: E402
from cloud_safety_gate import (  # noqa: E402
    LocalPEMSigner,
    generate_p256_keypair,
    sign_payload,
)

RealAsyncClient = httpx.AsyncClient
POLICY_HASH = "sha256:test-post-alert"


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    async def exists(self, *keys: str) -> int:
        return sum(1 for key in keys if key in self.data)


class CapturingTransport(httpx.AsyncBaseTransport):
    def __init__(self, status_code: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.status_code = status_code

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status_code, json={"status": "published"})


def make_worker(explanation_url: str) -> tuple[ActuationWorker, str, LocalPEMSigner]:
    private_pem, public_pem = generate_p256_keypair()
    signer = LocalPEMSigner(private_pem)
    worker = ActuationWorker(
        telecom=MockTelecomAdapter(),
        public_key_pem=public_pem,
        redis_client=FakeRedis(),
        escalation_timeout_s=3600.0,
        tier1_numbers=["+880100"],
        tier2_numbers=["+880200"],
        explanation_url=explanation_url,
    )
    return worker, public_pem, signer


def token_for(signer: LocalPEMSigner, severity: str, incident_id: str) -> tuple[dict, str]:
    payload = {
        "incident_id": incident_id,
        "patient_id": "p1",
        "severity": severity,
        "policy_hash": POLICY_HASH,
        "exp": int(time.time()) + 300,
    }
    return payload, sign_payload(signer, payload)


def patch_client(monkeypatch: Any, transport: CapturingTransport) -> None:
    def factory(**kwargs: Any) -> httpx.AsyncClient:
        return RealAsyncClient(transport=transport)

    monkeypatch.setattr(worker_module.httpx, "AsyncClient", factory)


async def test_p1_alert_triggers_explanation_after_fanout(monkeypatch: Any) -> None:
    transport = CapturingTransport()
    patch_client(monkeypatch, transport)
    worker, _, signer = make_worker("http://event-explanation:8002")
    payload, signature = token_for(signer, "P1", "inc-post-1")

    run = await worker.fan_out_incident(payload, signature)
    await asyncio.sleep(0.05)

    assert run.incident_id == "inc-post-1"
    assert run.results
    assert len(transport.requests) == 1
    request = transport.requests[0]
    assert request.url.path == "/api/v1/explanations"
    assert json.loads(request.content)["incident_id"] == "inc-post-1"


async def test_p2_alert_triggers_explanation(monkeypatch: Any) -> None:
    transport = CapturingTransport()
    patch_client(monkeypatch, transport)
    worker, _, signer = make_worker("http://event-explanation:8002")
    payload, signature = token_for(signer, "P2", "inc-post-2")

    await worker.fan_out_incident(payload, signature)
    await asyncio.sleep(0.05)

    assert len(transport.requests) == 1


async def test_p4_does_not_trigger_explanation(monkeypatch: Any) -> None:
    transport = CapturingTransport()
    patch_client(monkeypatch, transport)
    worker, _, signer = make_worker("http://event-explanation:8002")
    payload, signature = token_for(signer, "P4", "inc-post-3")

    await worker.fan_out_incident(payload, signature)
    await asyncio.sleep(0.05)

    assert transport.requests == []


async def test_no_url_means_no_explanation_call(monkeypatch: Any) -> None:
    transport = CapturingTransport()
    patch_client(monkeypatch, transport)
    worker, _, signer = make_worker("")
    payload, signature = token_for(signer, "P1", "inc-post-4")

    await worker.fan_out_incident(payload, signature)
    await asyncio.sleep(0.05)

    assert transport.requests == []


async def test_explanation_failure_never_breaks_actuation(monkeypatch: Any) -> None:
    transport = CapturingTransport(status_code=500)
    patch_client(monkeypatch, transport)
    worker, _, signer = make_worker("http://event-explanation:8002")
    payload, signature = token_for(signer, "P1", "inc-post-5")

    run = await worker.fan_out_incident(payload, signature)
    await asyncio.sleep(0.05)

    assert run.incident_id == "inc-post-5"
    assert run.results
    assert len(transport.requests) == 1
