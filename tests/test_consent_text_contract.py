"""REVOKED consent rejects every event with 403; docs must not claim blanket immunity."""

from __future__ import annotations

import ast
import base64
import hashlib
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from ingestion_adapter import (  # noqa: E402
    DeviceRecord,
    DeviceRegistry,
    IngestionAdapter,
    canonical_json,
)

DEVICE = "esp32s3-dhaka-bed-001"


class FakeDedup:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> Any:
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


class RevokedConsent:
    async def status(self, patient_id: str) -> str:
        return "REVOKED"


class RecordingPublisher:
    def __init__(self) -> None:
        self.topics: list[str] = []

    async def publish(self, topic: str, payload: str) -> None:
        self.topics.append(topic)


def make_adapter() -> tuple[IngestionAdapter, RecordingPublisher, Any]:
    key = ec.generate_private_key(ec.SECP256R1())
    public_pem = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("utf-8")
    )
    record = DeviceRecord(
        device_id=DEVICE,
        public_key_pem=public_pem,
        patient_id="p1",
        tenant_id="t1",
        telemetry_origin="EDGE_MQTT",
    )
    publisher = RecordingPublisher()
    adapter = IngestionAdapter(
        registry=DeviceRegistry({DEVICE: record}),
        consent=RevokedConsent(),
        dedup=FakeDedup(),
        publisher=publisher,
    )
    return adapter, publisher, key


def sign(key: Any, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(canonical_json(payload)).digest()
    return base64.b64encode(key.sign(digest, ec.ECDSA(hashes.SHA256()))).decode("ascii")


def make_payload(severity: str, event_type: str) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "device_id": DEVICE,
        "patient_id": "p1",
        "tenant_id": "t1",
        "telemetry_origin": "EDGE_MQTT",
        "event_type": event_type,
        "severity": severity,
        "privacy_paused": False,
    }
    if severity in {"P1", "P2"}:
        payload["event_id"] = f"evt-{severity.lower()}"
    else:
        payload["seq_no"] = 1
    return payload


async def test_revoked_consent_rejects_p1_p2_and_routine_with_403() -> None:
    adapter, publisher, key = make_adapter()
    cases = (("P1", "sos"), ("P2", "bed_exit"), ("P4", "wellness"))
    for severity, event_type in cases:
        payload = make_payload(severity, event_type)
        result = await adapter.ingest(payload, sign(key, payload))
        assert result.status_code == 403, severity
        assert "REVOKED" in result.body["error"]
    assert not publisher.topics


def _docstring(path: Path, name: str) -> str:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.ClassDef) and node.name == name:
            return ast.get_docstring(node) or ""
    raise AssertionError(f"{name} not found in {path}")


def test_priority_docs_acknowledge_revoked_consent_403() -> None:
    gate_doc = _docstring(ROOT / "app" / "precedence.py", "gate_allowed")
    assert "REVOKED" in gate_doc
    assert "403" in gate_doc
    assert "immune to all suppression" not in gate_doc
    engine_doc = _docstring(
        ROOT / "services" / "gateway_stage1" / "policy_engine.py", "PolicyEngine"
    )
    assert "REVOKED" in engine_doc
    assert "403" in engine_doc
