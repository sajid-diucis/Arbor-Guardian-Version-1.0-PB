"""CI-safe contract tests for the ESP32-S3 reference firmware.

The C++ message builder and bed logic are compiled with plain g++ so they run
on a computer. No board, Wi-Fi credentials, keys or patient data are involved.
"""
from __future__ import annotations

import base64
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))

from ingestion_adapter import (  # noqa: E402
    DeviceRecord,
    DeviceRegistry,
    IngestionAdapter,
    canonical_json,
)

FIRMWARE = ROOT / "firmware" / "esp32s3_bedroom_node"
DEVICE_ID = "esp32s3-dhaka-bed-001"


def make_keypair() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return private_pem, public_pem


def sign_cpp_bytes(private_pem: str, message: bytes) -> str:
    key = serialization.load_pem_private_key(private_pem.encode("utf-8"), password=None)
    digest = hashlib.sha256(message).digest()
    return base64.b64encode(key.sign(digest, ec.ECDSA(hashes.SHA256()))).decode("ascii")


@pytest.fixture(scope="session")
def cpp_binaries(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    build_dir = tmp_path_factory.mktemp("firmware-bin")
    include = FIRMWARE / "include"
    sources = [FIRMWARE / "src" / "telemetry_message.cpp", FIRMWARE / "src" / "bed_sensor.cpp"]

    builder = build_dir / "message_builder_cli"
    gpp = shutil.which("g++")
    assert gpp is not None
    subprocess.run(  # noqa: S603
        [
            gpp,
            "-std=c++17",
            "-Wall",
            "-Werror",
            f"-I{include}",
            *[str(path) for path in sources],
            str(FIRMWARE / "host" / "message_builder_cli.cpp"),
            "-o",
            str(builder),
        ],
        check=True,
    )

    bed_test = build_dir / "bed_sensor_test"
    subprocess.run(  # noqa: S603
        [
            shutil.which("g++") or "g++",
            "-std=c++17",
            "-Wall",
            "-Werror",
            f"-I{include}",
            str(FIRMWARE / "src" / "bed_sensor.cpp"),
            str(FIRMWARE / "host" / "bed_sensor_test.cpp"),
            "-o",
            str(bed_test),
        ],
        check=True,
    )

    queue_test = build_dir / "pending_queue_test"
    subprocess.run(  # noqa: S603
        [
            shutil.which("g++") or "g++",
            "-std=c++17",
            "-Wall",
            "-Werror",
            f"-I{include}",
            str(FIRMWARE / "host" / "pending_queue_test.cpp"),
            "-o",
            str(queue_test),
        ],
        check=True,
    )
    return {"builder": builder, "bed_test": bed_test, "queue_test": queue_test}


def run_builder(builder: Path, **values: Any) -> bytes:
    args = [str(builder)]
    for key, value in values.items():
        if value is None:
            args.append(f"{key}=null")
        elif isinstance(value, bool):
            args.append(f"{key}={'true' if value else 'false'}")
        else:
            args.append(f"{key}={value}")
    return subprocess.run(args, check=True, capture_output=True).stdout  # noqa: S603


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


@pytest.fixture
def key_pair() -> tuple[str, str]:
    return make_keypair()


@pytest.fixture
def private_pem(key_pair: tuple[str, str]) -> str:
    return key_pair[0]


@pytest.fixture
def public_pem(key_pair: tuple[str, str]) -> str:
    return key_pair[1]


@pytest.fixture
def adapter(private_pem: str, public_pem: str) -> IngestionAdapter:
    record = DeviceRecord(
        device_id=DEVICE_ID,
        public_key_pem=public_pem,
        patient_id="p1",
        tenant_id="t1",
        telemetry_origin="EDGE_MQTT",
    )
    return IngestionAdapter(
        registry=DeviceRegistry({DEVICE_ID: record}),
        consent=FakeConsent(),
        dedup=FakeDedup(),
        publisher=FakePublisher(),
    )


def test_cpp_message_matches_gateway_canonical_and_is_accepted(
    cpp_binaries: dict[str, Path], adapter: IngestionAdapter, private_pem: str
) -> None:
    message = run_builder(
        cpp_binaries["builder"],
        seq_no=1,
        bed_present=True,
        restlessness_idx=0.0,
        temp_c=28.0,
        humidity_pct=None,
        privacy_paused=False,
    )
    payload = json.loads(message)
    assert canonical_json(payload) == message
    assert b'"temp_c":28.0' in message
    assert b'"humidity_pct":null' in message

    signature = sign_cpp_bytes(private_pem, message)
    result = asyncio_run(adapter.ingest(payload, signature))
    assert result.status_code == 202


def test_cpp_message_half_degree_temperature(cpp_binaries: dict[str, Path]) -> None:
    message = run_builder(
        cpp_binaries["builder"],
        seq_no=2,
        bed_present=False,
        restlessness_idx=0.5,
        temp_c=28.5,
        humidity_pct=60.0,
        privacy_paused=False,
    )
    assert b'"temp_c":28.5' in message
    assert b'"seq_no":2' in message
    payload = json.loads(message)
    assert canonical_json(payload) == message


def test_changed_message_is_refused(
    cpp_binaries: dict[str, Path], adapter: IngestionAdapter, private_pem: str
) -> None:
    message = run_builder(
        cpp_binaries["builder"],
        seq_no=3,
        bed_present=True,
        temp_c=28.0,
        humidity_pct=60.0,
        privacy_paused=False,
    )
    payload = json.loads(message)
    signature = sign_cpp_bytes(private_pem, message)
    tampered = {**payload, "temp_c": 21.0}
    result = asyncio_run(adapter.ingest(tampered, signature))
    assert result.status_code == 403


def test_duplicate_seq_no_is_ignored(
    cpp_binaries: dict[str, Path], adapter: IngestionAdapter, private_pem: str
) -> None:
    message = run_builder(
        cpp_binaries["builder"],
        seq_no=4,
        bed_present=True,
        temp_c=28.0,
        humidity_pct=60.0,
        privacy_paused=False,
    )
    payload = json.loads(message)
    first = asyncio_run(adapter.ingest(payload, sign_cpp_bytes(private_pem, message)))
    assert first.status_code == 202

    second = asyncio_run(adapter.ingest(payload, sign_cpp_bytes(private_pem, message)))
    assert second.status_code == 200
    assert second.body["suppressed"] is True


def test_broken_wire_is_null_not_out_of_bed(
    cpp_binaries: dict[str, Path],
) -> None:
    result = subprocess.run(  # noqa: S603
        [str(cpp_binaries["bed_test"])], check=False, capture_output=True
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")

    message = run_builder(
        cpp_binaries["builder"],
        seq_no=5,
        bed_present=None,
        temp_c=28.0,
        humidity_pct=60.0,
        privacy_paused=False,
    )
    assert b'"bed_present":null' in message


def test_pending_queue_flushes_oldest_first_and_keeps_acute(
    cpp_binaries: dict[str, Path],
) -> None:
    result = subprocess.run(  # noqa: S603
        [str(cpp_binaries["queue_test"])], check=False, capture_output=True
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")


def test_null_bed_state_starts_no_absence() -> None:
    from stage1_worker import Stage1Worker

    dhaka = timezone(timedelta(hours=6))
    clock = {"now": datetime(2026, 1, 1, 22, 0, tzinfo=dhaka)}
    worker = Stage1Worker("sha256:contract-test")
    worker._now_local = lambda: clock["now"]  # type: ignore[method-assign]

    worker.on_telemetry("t", "p", {"bed_present": True})
    clock["now"] = clock["now"] + timedelta(minutes=25)
    worker.on_telemetry("t", "p", {"bed_present": True})

    clock["now"] = clock["now"] + timedelta(minutes=1)
    alert = worker.on_telemetry("t", "p", {"bed_present": None})
    if alert is not None:
        assert alert.severity not in {"P1", "P2"}
    assert worker.sessions.current("t/p").state != "ABSENT"


def asyncio_run(awaitable: Any) -> Any:
    import asyncio

    return asyncio.run(awaitable)
