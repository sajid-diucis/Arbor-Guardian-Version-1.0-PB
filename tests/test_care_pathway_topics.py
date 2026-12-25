"""care_pathway must subscribe to the v1/+/+/ topics the ingestion service publishes."""

from __future__ import annotations

import base64
import hashlib
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "care_pathway"))

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from ingestion_adapter import (  # noqa: E402
    DeviceRecord,
    DeviceRegistry,
    IngestionAdapter,
    canonical_json,
)

import services.care_pathway.main as care_main  # noqa: E402

DEVICE = "esp32s3-dhaka-bed-001"


def topic_matches(topic: str, wildcard: str) -> bool:
    topic_parts = topic.split("/")
    pattern_parts = wildcard.split("/")
    for index, pattern in enumerate(pattern_parts):
        if pattern == "#":
            return True
        if index >= len(topic_parts):
            return False
        if pattern != "+" and pattern != topic_parts[index]:
            return False
    return len(topic_parts) == len(pattern_parts)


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


class FakeConsent:
    async def status(self, patient_id: str) -> str:
        return "ACTIVE"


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
        consent=FakeConsent(),
        dedup=FakeDedup(),
        publisher=publisher,
    )
    return adapter, publisher, key


def sign(key: Any, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(canonical_json(payload)).digest()
    return base64.b64encode(key.sign(digest, ec.ECDSA(hashes.SHA256()))).decode("ascii")


async def test_ingestion_topics_match_care_pathway_subscriptions() -> None:
    adapter, publisher, key = make_adapter()
    routine = {
        "device_id": DEVICE,
        "patient_id": "p1",
        "tenant_id": "t1",
        "telemetry_origin": "EDGE_MQTT",
        "seq_no": 1,
        "event_type": "wellness",
        "severity": "P4",
        "privacy_paused": False,
    }
    acute = {
        "device_id": DEVICE,
        "patient_id": "p1",
        "tenant_id": "t1",
        "telemetry_origin": "EDGE_MQTT",
        "event_id": "evt-acute-1",
        "event_type": "sos",
        "severity": "P1",
        "code": "P1_ESCALATION",
    }
    routine_result = await adapter.ingest(routine, sign(key, routine))
    acute_result = await adapter.ingest(acute, sign(key, acute))
    assert routine_result.status_code == 202
    assert acute_result.status_code == 202

    assert publisher.topics == [
        "v1/t1/p1/telemetry/canonical",
        "v1/t1/p1/events/acute",
    ]
    for topic in publisher.topics:
        assert any(
            topic_matches(topic, wildcard) for wildcard in care_main.MQTT_SUBSCRIPTIONS
        ), topic

    p2_answer = "v1/t1/p1/safety/p2_check_answer"
    assert any(
        topic_matches(p2_answer, wildcard) for wildcard in care_main.MQTT_SUBSCRIPTIONS
    )
    for wildcard in care_main.MQTT_SUBSCRIPTIONS:
        assert wildcard.startswith("v1/+/+/")


async def test_topic_dispatch_routes_telemetry_and_classified() -> None:
    assert care_main.is_telemetry_topic("v1/t1/p1/telemetry/canonical")
    assert not care_main.is_telemetry_topic("v1/t1/p1/events/acute")
    assert not care_main.is_telemetry_topic("v1/t1/p1/safety/classified")
    assert not care_main.is_telemetry_topic("v1/t1/p1/safety/p2_check_answer")
