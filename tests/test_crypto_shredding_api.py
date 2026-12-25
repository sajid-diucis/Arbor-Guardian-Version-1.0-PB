from __future__ import annotations

import base64
import copy
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))
sys.path.insert(0, str(ROOT / "services" / "ai_governance"))

from crypto_shredding import (  # noqa: E402
    CryptoShreddingConfigError,
    decrypt_subject,
    generate_master_key,
    store_patient_subject,
    unwrap_dek,
)
from governance_api import ConsentStore, WormAuditLog, create_app  # noqa: E402

PATIENT = "p-made-up"
OTHER = "p-other"
SHRED_URL = f"/api/v1/patients/{PATIENT}/crypto-shred"


class FakeShredConn:
    def __init__(self) -> None:
        self.patient_dek: dict[str, tuple[str, bytes]] = {}
        self.safety_gate_audit: list[dict[str, Any]] = []
        self.note_search_index: list[dict[str, Any]] = []

    async def fetchrow(self, query: str, *args: Any) -> Any:
        if "FROM patient_dek" in query:
            patient_id = args[0]
            if patient_id not in self.patient_dek:
                return None
            dek_id, dek_ciphertext = self.patient_dek[patient_id]
            return {
                "patient_id": patient_id,
                "dek_id": dek_id,
                "dek_ciphertext": dek_ciphertext,
            }
        raise AssertionError(f"unexpected fetchrow: {query}")

    async def fetch(self, query: str, *args: Any) -> list[Any]:
        raise AssertionError(f"unexpected fetch: {query}")

    async def execute(self, query: str, *args: Any) -> str:
        if query.startswith("INSERT INTO patient_dek"):
            patient_id, dek_id, dek_ciphertext = args
            self.patient_dek[patient_id] = (dek_id, dek_ciphertext)
            return "INSERT 0 1"
        if query.startswith("INSERT INTO safety_gate_audit"):
            incident_id, patient_id, dek_id, subject_enc = args
            self.safety_gate_audit.append(
                {
                    "incident_id": incident_id,
                    "patient_id": patient_id,
                    "dek_id": dek_id,
                    "subject_enc": subject_enc,
                }
            )
            return "INSERT 0 1"
        if query.startswith("DELETE FROM patient_dek"):
            patient_id = args[0]
            if patient_id in self.patient_dek:
                del self.patient_dek[patient_id]
                return "DELETE 1"
            return "DELETE 0"
        if query.startswith("DELETE FROM note_search_index"):
            patient_id = args[0]
            before = len(self.note_search_index)
            self.note_search_index = [
                row for row in self.note_search_index if row["patient_id"] != patient_id
            ]
            return f"DELETE {before - len(self.note_search_index)}"
        raise AssertionError(f"unexpected execute: {query}")


class FakePool:
    def __init__(self, conn: FakeShredConn) -> None:
        self.conn = conn

    def acquire(self) -> Any:
        conn = self.conn

        class _Ctx:
            async def __aenter__(self) -> FakeShredConn:
                return conn

            async def __aexit__(self, *exc: Any) -> bool:
                return False

        return _Ctx()


def _master_key() -> bytes:
    return base64.urlsafe_b64decode(generate_master_key().encode("ascii"))


async def _seed(conn: FakeShredConn, key: bytes) -> None:
    await store_patient_subject(conn, PATIENT, "inc-001", "Made-Up Person, 12 Fictional Lane", key)
    await store_patient_subject(conn, OTHER, "inc-002", "Other Fictional Person", key)
    conn.note_search_index.extend(
        [
            {"patient_id": PATIENT, "note_id": "n1", "text": "made-up search row"},
            {"patient_id": PATIENT, "note_id": "n2", "text": "another made-up row"},
            {"patient_id": OTHER, "note_id": "n3", "text": "other patient row"},
        ]
    )


def _make_app(tmp_path: Path, pool: FakePool | None) -> Any:
    return create_app(
        store=ConsentStore(),
        audit=WormAuditLog(tmp_path / "governance_audit.jsonl"),
        pg_pool=pool,
    )


async def _post_shred(app: Any, role: str) -> httpx.Response:
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(SHRED_URL, headers={"X-Role": role})


@pytest.mark.parametrize("role", ["", "caregiver", "family", "viewer"])
async def test_unauthorised_role_cannot_shred(tmp_path: Path, role: str) -> None:
    conn = FakeShredConn()
    await _seed(conn, _master_key())
    app = _make_app(tmp_path, FakePool(conn))
    response = await _post_shred(app, role)
    assert response.status_code == 403
    assert PATIENT in conn.patient_dek
    assert len(conn.note_search_index) == 3
    assert len(conn.safety_gate_audit) == 2


@pytest.mark.parametrize("role", ["privacy_officer", "admin"])
async def test_authorised_shred_erases_data_but_not_audit(tmp_path: Path, role: str) -> None:
    conn = FakeShredConn()
    key = _master_key()
    await _seed(conn, key)
    audit_before = copy.deepcopy(conn.safety_gate_audit)
    subject_enc = conn.safety_gate_audit[0]["subject_enc"]
    app = _make_app(tmp_path, FakePool(conn))
    response = await _post_shred(app, role)
    assert response.status_code == 200
    assert response.json() == {"patient_id": PATIENT, "status": "shredded", "dek_erased": 1}
    assert PATIENT not in conn.patient_dek
    assert [row["patient_id"] for row in conn.note_search_index] == [OTHER]
    assert conn.safety_gate_audit == audit_before
    other_dek = unwrap_dek(key, conn.patient_dek[OTHER][1])
    with pytest.raises(CryptoShreddingConfigError):
        decrypt_subject(other_dek, subject_enc)
    other_row = next(row for row in conn.safety_gate_audit if row["patient_id"] == OTHER)
    assert decrypt_subject(other_dek, other_row["subject_enc"]) == "Other Fictional Person"
    audit_lines = (tmp_path / "governance_audit.jsonl").read_text().splitlines()
    assert any("CRYPTO_SHRED" in line for line in audit_lines)


async def test_shred_is_idempotent_and_keeps_audit(tmp_path: Path) -> None:
    conn = FakeShredConn()
    await _seed(conn, _master_key())
    app = _make_app(tmp_path, FakePool(conn))
    first = await _post_shred(app, "privacy_officer")
    assert first.status_code == 200
    audit_before = copy.deepcopy(conn.safety_gate_audit)
    second = await _post_shred(app, "privacy_officer")
    assert second.status_code == 200
    assert second.json()["dek_erased"] == 0
    assert conn.safety_gate_audit == audit_before


async def test_shred_requires_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = _make_app(tmp_path, None)
    response = await _post_shred(app, "admin")
    assert response.status_code == 503
