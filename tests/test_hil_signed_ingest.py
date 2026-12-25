"""CI tests: --signed HIL simulator vs the ingestion service's verification path."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from ingestion_adapter import (  # noqa: E402
    DeviceRecord,
    DeviceRegistry,
    IngestionAdapter,
    IngestionSettings,
    canonical_json,
    create_app,
)


def _load_simulator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "hil_simulator", ROOT / "simulator" / "hil_simulator.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sim = _load_simulator()

DEVICE = "esp32s3-dhaka-bed-001"
INGEST_PATH = "/api/v1/ingest"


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


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    async def publish(self, topic: str, payload: str) -> None:
        self.published.append((topic, payload))


def make_adapter(
    public_pem: str,
) -> tuple[IngestionAdapter, FakeDedup, FakePublisher]:
    record = DeviceRecord(
        device_id=DEVICE,
        public_key_pem=public_pem,
        patient_id="p1",
        tenant_id="t1",
        telemetry_origin=sim.DEFAULT_TELEMETRY_ORIGIN,
    )
    dedup = FakeDedup()
    publisher = FakePublisher()
    adapter = IngestionAdapter(
        registry=DeviceRegistry({DEVICE: record}),
        consent=FakeConsent(),
        dedup=dedup,
        publisher=publisher,
    )
    return adapter, dedup, publisher


def make_app(public_pem: str) -> tuple[Any, FakeDedup, FakePublisher]:
    adapter, dedup, publisher = make_adapter(public_pem)
    return create_app(adapter, IngestionSettings()), dedup, publisher


def signed_payload(key: Any, seq_no: int) -> tuple[dict[str, Any], str]:
    payload = sim.make_signed_payload(
        "t1", "p1", DEVICE, seq_no, telemetry_origin=sim.DEFAULT_TELEMETRY_ORIGIN
    )
    return payload, sim.sign_payload(key, payload)


async def post(app: Any, payload: dict[str, Any], signature: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://ingest") as client:
        return await sim.post_signed(client, INGEST_PATH, payload, signature)


def test_simulator_canonical_json_matches_ingestion() -> None:
    payload = sim.make_signed_payload(
        "t1", "p1", DEVICE, 1, telemetry_origin=sim.DEFAULT_TELEMETRY_ORIGIN
    )
    payload["note_bn"] = "বাংলা"
    assert sim.canonical_json(payload) == canonical_json(payload)


async def test_signed_message_is_accepted_and_marked_simulated() -> None:
    key = sim.generate_runtime_key()
    app, dedup, publisher = make_app(sim.public_key_pem(key))
    payload, signature = signed_payload(key, 1)

    response = await post(app, payload, signature)

    assert response.status_code == 202
    body = response.json()
    assert body["accepted"] is True
    assert body["acute"] is False
    assert len(publisher.published) == 1
    topic, published_raw = publisher.published[0]
    assert topic == "v1/t1/p1/telemetry/canonical"
    published = json.loads(published_raw)
    assert published["simulated"] is True
    assert published["seq_no"] == 1
    assert published["device_id"] == DEVICE
    assert f"dedup:seq:{DEVICE}:1" in dedup.data


async def test_changed_message_is_rejected() -> None:
    key = sim.generate_runtime_key()
    app, _, publisher = make_app(sim.public_key_pem(key))
    payload, signature = signed_payload(key, 1)
    payload["temp_c"] = 99.9

    response = await post(app, payload, signature)

    assert response.status_code == 403
    assert response.json()["error"] == "payload signature invalid"
    assert publisher.published == []


async def test_wrong_runtime_key_is_rejected() -> None:
    enrolled_key = sim.generate_runtime_key()
    app, _, publisher = make_app(sim.public_key_pem(enrolled_key))
    other_key = sim.generate_runtime_key()
    payload, signature = signed_payload(other_key, 1)

    response = await post(app, payload, signature)

    assert response.status_code == 403
    assert publisher.published == []


async def test_repeated_message_is_not_published_twice() -> None:
    key = sim.generate_runtime_key()
    app, _, publisher = make_app(sim.public_key_pem(key))
    payload, signature = signed_payload(key, 1)

    first = await post(app, payload, signature)
    second = await post(app, payload, signature)

    assert first.status_code == 202
    assert second.status_code == 200
    assert second.json()["suppressed"] is True
    assert second.json()["reason"] == "duplicate"
    assert len(publisher.published) == 1


async def test_raised_seq_no_publishes_next_message() -> None:
    key = sim.generate_runtime_key()
    app, _, publisher = make_app(sim.public_key_pem(key))
    first_payload, first_signature = signed_payload(key, 1)
    second_payload, second_signature = signed_payload(key, 2)

    first = await post(app, first_payload, first_signature)
    second = await post(app, second_payload, second_signature)

    assert first.status_code == 202
    assert second.status_code == 202
    assert len(publisher.published) == 2
    assert json.loads(publisher.published[1][1])["seq_no"] == 2


async def test_registry_out_enrolls_runtime_key(tmp_path: Path) -> None:
    key = sim.generate_runtime_key()
    registry_path = tmp_path / "device_registry.json"
    sim.write_registry(
        registry_path,
        DEVICE,
        "t1",
        "p1",
        sim.public_key_pem(key),
        sim.DEFAULT_TELEMETRY_ORIGIN,
    )
    registry = DeviceRegistry.from_json(registry_path)
    record = registry.lookup(DEVICE)
    assert record is not None
    assert record.public_key_pem == sim.public_key_pem(key)

    dedup = FakeDedup()
    publisher = FakePublisher()
    adapter = IngestionAdapter(
        registry=registry, consent=FakeConsent(), dedup=dedup, publisher=publisher
    )
    app = create_app(adapter, IngestionSettings(registry_path=registry_path))
    payload, signature = signed_payload(key, 1)

    response = await post(app, payload, signature)

    assert response.status_code == 202
    assert len(publisher.published) == 1
