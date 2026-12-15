from __future__ import annotations

import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

POLICY_PATH = Path(__file__).with_name("policy.json")


class GatePolicyError(RuntimeError):
    pass


def canonical_policy_bytes() -> bytes:
    return json.dumps(
        json.loads(POLICY_PATH.read_text(encoding="utf-8")),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def compute_policy_hash() -> str:
    return "sha256:" + hashlib.sha256(canonical_policy_bytes()).hexdigest()


def generate_keypair() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private_pem = key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    ).decode("utf-8")
    public_pem = key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    ).decode("utf-8")
    return private_pem, public_pem


def sign_policy(private_key_pem: str) -> str:
    key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    return key.sign(canonical_policy_bytes(), ec.ECDSA(hashes.SHA256())).hex()


def verify_policy(public_key_pem: str, signature_hex: str) -> bool:
    try:
        key = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
        key.verify(
            bytes.fromhex(signature_hex), canonical_policy_bytes(), ec.ECDSA(hashes.SHA256())
        )
        return True
    except Exception:
        return False


class GatePolicy:
    """Dual-gate policy parity: identical hash + ECDSA P-256 signature on both gates."""

    def __init__(
        self,
        expected_hash: str | None = None,
        public_key_pem: str | None = None,
        signature_hex: str | None = None,
        require_signature: bool = True,
    ) -> None:
        self.expected_hash = expected_hash
        self.public_key_pem = public_key_pem
        self.signature_hex = signature_hex
        self.require_signature = require_signature

    @property
    def computed_hash(self) -> str:
        return compute_policy_hash()

    def hash_parity_ok(self) -> bool:
        return self.expected_hash is None or self.computed_hash == self.expected_hash

    def signature_ok(self) -> bool:
        if not self.require_signature:
            return True
        if not self.public_key_pem or not self.signature_hex:
            return False
        return verify_policy(self.public_key_pem, self.signature_hex)

    def enforce(self) -> None:
        if not (self.hash_parity_ok() and self.signature_ok()):
            raise GatePolicyError(
                "SAFETY_POLICY_HASH mismatch or ECDSA P-256 verification failed; fail closed"
            )
