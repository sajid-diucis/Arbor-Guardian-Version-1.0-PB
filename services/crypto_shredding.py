from __future__ import annotations

import base64
import binascii
import logging
import os
import secrets
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg
from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger("crypto.shredding")

DEK_BYTES = 32
SAFETY_GATE_DEK_KEY_ENV = "SAFETY_GATE_DEK_KEY"


class CryptoShreddingConfigError(RuntimeError):
    pass


def master_key_from_env() -> bytes:
    raw = os.getenv(SAFETY_GATE_DEK_KEY_ENV, "")
    if not raw:
        raise CryptoShreddingConfigError(
            f"{SAFETY_GATE_DEK_KEY_ENV} is required for crypto-shredding; "
            "generate one with: python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\""
        )
    try:
        key = base64.urlsafe_b64decode(raw.encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise CryptoShreddingConfigError(
            f"{SAFETY_GATE_DEK_KEY_ENV} must be URL-safe base64"
        ) from exc
    if len(key) != DEK_BYTES:
        raise CryptoShreddingConfigError(
            f"{SAFETY_GATE_DEK_KEY_ENV} must decode to exactly {DEK_BYTES} bytes"
        )
    return key


def generate_master_key() -> str:
    return Fernet.generate_key().decode("ascii")


def generate_dek() -> bytes:
    return secrets.token_bytes(DEK_BYTES)


def _fernet_for_key(key: bytes) -> Fernet:
    if len(key) != DEK_BYTES:
        raise CryptoShreddingConfigError(f"key must be exactly {DEK_BYTES} bytes")
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_subject(dek: bytes, subject: str) -> bytes:
    return _fernet_for_key(dek).encrypt(subject.encode("utf-8"))


def decrypt_subject(dek: bytes, ciphertext: bytes) -> str:
    try:
        return _fernet_for_key(dek).decrypt(ciphertext).decode("utf-8")
    except InvalidToken as exc:
        raise CryptoShreddingConfigError("patient DEK failed to decrypt subject") from exc


def wrap_dek(master_key: bytes, dek: bytes) -> bytes:
    return _fernet_for_key(master_key).encrypt(dek)


def unwrap_dek(master_key: bytes, ciphertext: bytes) -> bytes:
    try:
        return _fernet_for_key(master_key).decrypt(ciphertext)
    except InvalidToken as exc:
        raise CryptoShreddingConfigError("master key failed to unwrap patient DEK") from exc


class ShreddingConnection(Protocol):
    async def fetchrow(self, query: str, *args: Any) -> Any: ...

    async def fetch(self, query: str, *args: Any) -> list[Any]: ...

    async def execute(self, query: str, *args: Any) -> str: ...


@dataclass(frozen=True)
class StoredSubject:
    patient_id: str
    incident_id: str
    dek_id: str
    subject_enc: bytes


def _row_to_stored_subject(row: Any) -> StoredSubject:
    return StoredSubject(
        patient_id=str(row["patient_id"]),
        incident_id=str(row["incident_id"]),
        dek_id=str(row["dek_id"]),
        subject_enc=bytes(row["subject_enc"]),
    )


def _row_to_wrapped_dek(row: Any) -> tuple[str, str, bytes]:
    return str(row["patient_id"]), str(row["dek_id"]), bytes(row["dek_ciphertext"])


async def store_patient_subject(
    conn: ShreddingConnection,
    patient_id: str,
    incident_id: str,
    subject: str,
    master_key: bytes,
) -> str:
    dek_row = await conn.fetchrow(
        "SELECT patient_id, dek_id, dek_ciphertext FROM patient_dek WHERE patient_id = $1",
        patient_id,
    )
    if dek_row is None:
        dek = generate_dek()
        dek_id = secrets.token_hex(16)
        await conn.execute(
            "INSERT INTO patient_dek (patient_id, dek_id, dek_ciphertext, created_at) "
            "VALUES ($1, $2, $3, now())",
            patient_id,
            dek_id,
            wrap_dek(master_key, dek),
        )
    else:
        _, dek_id, dek_ciphertext = _row_to_wrapped_dek(dek_row)
        dek = unwrap_dek(master_key, dek_ciphertext)

    subject_enc = encrypt_subject(dek, subject)
    await conn.execute(
        "INSERT INTO safety_gate_audit "
        "(incident_id, patient_id, dek_id, subject_enc, created_at) "
        "VALUES ($1, $2, $3, $4, now())",
        incident_id,
        patient_id,
        dek_id,
        subject_enc,
    )
    return dek_id


async def rotate_patient_dek(
    conn: ShreddingConnection, patient_id: str, master_key: bytes
) -> str:
    row = await conn.fetchrow(
        "SELECT patient_id, dek_id, dek_ciphertext FROM patient_dek WHERE patient_id = $1",
        patient_id,
    )
    if row is None:
        raise CryptoShreddingConfigError(f"no DEK exists for patient {patient_id}")
    _, _old_dek_id, old_ciphertext = _row_to_wrapped_dek(row)
    old_dek = unwrap_dek(master_key, old_ciphertext)

    rows = await conn.fetch(
        "SELECT patient_id, incident_id, dek_id, subject_enc FROM safety_gate_audit "
        "WHERE patient_id = $1",
        patient_id,
    )
    subjects = [_row_to_stored_subject(row) for row in rows]

    new_dek = generate_dek()
    new_dek_id = secrets.token_hex(16)
    await conn.execute(
        "UPDATE patient_dek SET dek_id = $1, dek_ciphertext = $2 WHERE patient_id = $3",
        new_dek_id,
        wrap_dek(master_key, new_dek),
        patient_id,
    )
    for subject in subjects:
        plaintext = decrypt_subject(old_dek, subject.subject_enc)
        await conn.execute(
            "UPDATE safety_gate_audit SET dek_id = $1, subject_enc = $2 "
            "WHERE incident_id = $3 AND patient_id = $4",
            new_dek_id,
            encrypt_subject(new_dek, plaintext),
            subject.incident_id,
            patient_id,
        )
    return new_dek_id


async def erase_patient_search_records(conn: ShreddingConnection, patient_id: str) -> int:
    """Search index rows hold derived plaintext; erasure must remove them."""
    try:
        status = await conn.execute(
            "DELETE FROM note_search_index WHERE patient_id = $1", patient_id
        )
    except asyncpg.UndefinedTableError:
        return 0
    return int(status.split()[-1]) if status else 0


async def erase_patient_dek(conn: ShreddingConnection, patient_id: str) -> int:
    status = await conn.execute("DELETE FROM patient_dek WHERE patient_id = $1", patient_id)
    erased = int(status.split()[-1]) if status else 0
    removed_search = await erase_patient_search_records(conn, patient_id)
    log.info(
        "crypto-shredded DEK for patient %s (WORM ledger untouched; %d search records removed)",
        patient_id,
        removed_search,
    )
    return erased
