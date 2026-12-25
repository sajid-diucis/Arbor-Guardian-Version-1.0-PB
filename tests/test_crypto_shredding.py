from __future__ import annotations

import asyncio
import base64
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from crypto_shredding import (  # noqa: E402
    CryptoShreddingConfigError,
    decrypt_subject,
    erase_patient_dek,
    generate_dek,
    generate_master_key,
    master_key_from_env,
    rotate_patient_dek,
    store_patient_subject,
    unwrap_dek,
    wrap_dek,
)


class FakeConn:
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
        if "FROM safety_gate_audit" in query and "WHERE patient_id" in query:
            patient_id = args[0]
            return [
                dict(row) for row in self.safety_gate_audit if row["patient_id"] == patient_id
            ]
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
                    "patient_id": patient_id,
                    "incident_id": incident_id,
                    "dek_id": dek_id,
                    "subject_enc": subject_enc,
                }
            )
            return "INSERT 0 1"
        if query.startswith("UPDATE patient_dek"):
            new_dek_id, new_ciphertext, patient_id = args
            if patient_id in self.patient_dek:
                self.patient_dek[patient_id] = (new_dek_id, new_ciphertext)
                return "UPDATE 1"
            return "UPDATE 0"
        if query.startswith("UPDATE safety_gate_audit"):
            new_dek_id, subject_enc, incident_id, patient_id = args
            for row in self.safety_gate_audit:
                if row["incident_id"] == incident_id and row["patient_id"] == patient_id:
                    row["dek_id"] = new_dek_id
                    row["subject_enc"] = subject_enc
                    return "UPDATE 1"
            return "UPDATE 0"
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


def _master_key() -> bytes:
    return base64.urlsafe_b64decode(generate_master_key().encode("ascii"))


def test_distinct_deks_per_patient() -> None:
    conn = FakeConn()
    key = _master_key()

    async def run() -> None:
        await store_patient_subject(conn, "p1", "i1", "patient-one-identifier", key)
        await store_patient_subject(conn, "p2", "i2", "patient-two-identifier", key)

    asyncio.run(run())
    p1_dek_id, p1_ct = conn.patient_dek["p1"]
    p2_dek_id, p2_ct = conn.patient_dek["p2"]
    assert p1_dek_id != p2_dek_id
    assert p1_ct != p2_ct


def test_rotate_preserves_decryptable_content() -> None:
    conn = FakeConn()
    key = _master_key()

    async def run() -> None:
        await store_patient_subject(conn, "p1", "i1", "subject-abc", key)
        await rotate_patient_dek(conn, "p1", key)

    asyncio.run(run())
    dek_id, dek_ciphertext = conn.patient_dek["p1"]
    dek = unwrap_dek(key, dek_ciphertext)
    row = next(row for row in conn.safety_gate_audit if row["patient_id"] == "p1")
    assert row["dek_id"] == dek_id
    assert decrypt_subject(dek, row["subject_enc"]) == "subject-abc"


def test_erase_dek_makes_subjects_unrecoverable() -> None:
    conn = FakeConn()
    key = _master_key()

    async def run() -> None:
        await store_patient_subject(conn, "p1", "i1", "subject-abc", key)
        erased = await erase_patient_dek(conn, "p1")
        assert erased == 1

    asyncio.run(run())
    assert conn.patient_dek == {}
    assert len(conn.safety_gate_audit) == 1
    assert all(row["subject_enc"] for row in conn.safety_gate_audit)


def test_erase_removes_search_records() -> None:
    conn = FakeConn()
    key = _master_key()
    conn.note_search_index.extend(
        [
            {"note_id": "n1", "patient_id": "p1"},
            {"note_id": "n2", "patient_id": "p2"},
        ]
    )

    async def run() -> None:
        await store_patient_subject(conn, "p1", "i1", "subject-abc", key)
        erased = await erase_patient_dek(conn, "p1")
        assert erased == 1

    asyncio.run(run())
    assert [row["patient_id"] for row in conn.note_search_index] == ["p2"]
    assert conn.patient_dek == {}


def test_master_key_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SAFETY_GATE_DEK_KEY", raising=False)
    with pytest.raises(CryptoShreddingConfigError):
        master_key_from_env()


def test_generated_master_key_roundtrip() -> None:
    key = _master_key()
    dek = generate_dek()
    assert unwrap_dek(key, wrap_dek(key, dek)) == dek
