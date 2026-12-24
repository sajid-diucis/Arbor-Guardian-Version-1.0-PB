from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Any, Protocol, cast

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ec import (
    EllipticCurvePrivateKey,
    EllipticCurvePublicKey,
)

ACTUATION_TOKEN_TTL_S = 60
PROVENANCE_DETERMINISTIC_EDGE_GATE = "DETERMINISTIC_EDGE_GATE"


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def generate_p256_keypair() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return private_pem, public_pem


class ECDSASigner(Protocol):
    def sign_digest(self, digest: bytes) -> bytes:
        """Sign a SHA-256 digest and return a DER ECDSA signature."""


class LocalPEMSigner:
    def __init__(self, private_key_pem: str) -> None:
        self._key = cast(
            EllipticCurvePrivateKey,
            serialization.load_pem_private_key(
                private_key_pem.encode("utf-8"), password=None
            ),
        )

    def sign_digest(self, digest: bytes) -> bytes:
        return self._key.sign(digest, ec.ECDSA(hashes.SHA256()))


class AwsKmsSigner:
    """AWS KMS ECDSA_SHA_256 signer; boto3 client is injected by the caller."""

    def __init__(self, kms_client: Any, key_id: str) -> None:
        self.kms_client = kms_client
        self.key_id = key_id

    def sign_digest(self, digest: bytes) -> bytes:
        response = self.kms_client.sign(
            KeyId=self.key_id,
            Message=digest,
            MessageType="DIGEST",
            SigningAlgorithm="ECDSA_SHA_256",
        )
        return bytes(response["Signature"])


class GcpKmsSigner:
    """GCP Cloud KMS asymmetric P-256 signer; client is injected by the caller."""

    def __init__(self, kms_client: Any, key_name: str) -> None:
        self.kms_client = kms_client
        self.key_name = key_name

    def sign_digest(self, digest: bytes) -> bytes:
        response = self.kms_client.asymmetric_sign(
            name=self.key_name,
            digest={"sha256": base64.b64encode(digest).decode("ascii")},
        )
        return base64.b64decode(response["signature"])


def sign_payload(signer: ECDSASigner, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(canonical_json(payload)).digest()
    return base64.b64encode(signer.sign_digest(digest)).decode("ascii")


def verify_detached(payload: dict[str, Any], signature_b64: str, public_key_pem: str) -> bool:
    try:
        key = cast(
            EllipticCurvePublicKey,
            serialization.load_pem_public_key(public_key_pem.encode("utf-8")),
        )
        digest = hashlib.sha256(canonical_json(payload)).digest()
        key.verify(base64.b64decode(signature_b64), digest, ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False


class ActuationTokenError(RuntimeError):
    pass


class PolicyMismatchError(RuntimeError):
    pass


class ProvenanceError(RuntimeError):
    pass


class ConsentRevokedError(RuntimeError):
    pass


@dataclass(frozen=True)
class ActuationToken:
    incident_id: str
    patient_id: str
    severity: str
    policy_hash: str
    exp: int

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> ActuationToken:
        try:
            return cls(
                incident_id=str(payload["incident_id"]),
                patient_id=str(payload["patient_id"]),
                severity=str(payload["severity"]),
                policy_hash=str(payload["policy_hash"]),
                exp=int(payload["exp"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ActuationTokenError("actuation token fields missing or malformed") from exc

    def to_payload(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "patient_id": self.patient_id,
            "severity": self.severity,
            "policy_hash": self.policy_hash,
            "exp": self.exp,
        }

    def is_expired(self, now: float | None = None) -> bool:
        return self.exp <= int(now or time.time())


def verify_actuation_token(
    payload: dict[str, Any],
    signature_b64: str,
    public_key_pem: str,
    *,
    now: float | None = None,
) -> ActuationToken:
    if not verify_detached(payload, signature_b64, public_key_pem):
        raise ActuationTokenError("actuation token signature invalid")
    token = ActuationToken.from_payload(payload)
    if token.is_expired(now):
        raise ActuationTokenError("actuation token expired")
    return token


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now(UTC).isoformat()


def _hash(timestamp: str, prev_hash: str, entry: dict[str, Any]) -> str:
    payload = json.dumps(
        {"timestamp": timestamp, "prev_hash": prev_hash, "entry": entry},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class WormAuditLog:
    """Append-only hash-chained audit log shared by Cloud Safety Gate and Dispatcher."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return "0" * 64
        last = ""
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    last = line
        if not last:
            return "0" * 64
        return json.loads(last)["hash"]

    def append(self, entry: dict[str, Any]) -> str:
        timestamp = _now_iso()
        prev_hash = self._last_hash()
        record: dict[str, Any] = {
            "timestamp": timestamp,
            "prev_hash": prev_hash,
            "entry": entry,
            "hash": _hash(timestamp, prev_hash, entry),
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        return record["hash"]

    def verify_chain(self) -> bool:
        if not self.path.exists():
            return True
        prev_hash = "0" * 64
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record = json.loads(line)
                if record["prev_hash"] != prev_hash:
                    return False
                expected_hash = _hash(record["timestamp"], record["prev_hash"], record["entry"])
                if expected_hash != record["hash"]:
                    return False
                prev_hash = record["hash"]
        return True


class ConsentStore:
    """Redis-first consent with PostgreSQL fallback; live <=30s revocation."""

    def __init__(
        self,
        redis_client: Any,
        postgres_pool: Any | None = None,
        ttl_s: int = 30,
    ) -> None:
        self.redis = redis_client
        self.postgres_pool = postgres_pool
        self.ttl_s = ttl_s

    async def _read_redis(self, key: str) -> str | None:
        raw = await self.redis.get(key)
        if raw is None:
            return None
        return raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)

    async def set_revoked(self, patient_id: str) -> None:
        await self.redis.set(f"consent:{patient_id}", "REVOKED", ex=self.ttl_s)

    async def set_granted(self, patient_id: str) -> None:
        await self.redis.set(f"consent:{patient_id}", "GRANTED", ex=self.ttl_s)

    async def status(self, patient_id: str) -> str:
        status = await self._read_redis(f"consent:{patient_id}")
        if status is not None:
            return status
        if self.postgres_pool is not None:
            async with self.postgres_pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT status FROM consent_registry WHERE user_id = $1", patient_id
                )
            status = row["status"] if row else "GRANTED"
            await self.redis.set(f"consent:{patient_id}", status, ex=self.ttl_s)
            return str(status)
        return "GRANTED"

    async def is_revoked(self, patient_id: str) -> bool:
        return (await self.status(patient_id)).upper() == "REVOKED"


class CloudSafetyGate:
    """Cloud gate: policy parity, live consent, deterministic provenance, token minting."""

    def __init__(
        self,
        *,
        policy_hash: str,
        signer: ECDSASigner,
        public_key_pem: str,
        audit: WormAuditLog,
        consent_store: ConsentStore | None = None,
        now_fn: Any = time.time,
    ) -> None:
        self.policy_hash = policy_hash
        self.signer = signer
        self.public_key_pem = public_key_pem
        self.audit = audit
        self.consent_store = consent_store
        self._now_fn = now_fn

    async def validate_dispatch(self, payload: dict[str, Any]) -> None:
        if payload.get("policy_hash") != self.policy_hash:
            raise PolicyMismatchError("SAFETY_POLICY_HASH mismatch; fail closed")
        severity = str(payload.get("severity", ""))
        deterministic_only = severity in {"P1", "P2"}
        if deterministic_only and payload.get("provenance") != PROVENANCE_DETERMINISTIC_EDGE_GATE:
            raise ProvenanceError("P1/P2 dispatch requires DETERMINISTIC_EDGE_GATE provenance")
        patient_id = str(payload.get("patient_id") or payload.get("device_id") or "")
        if self.consent_store is not None:
            consent_status = str(await self.consent_store.status(patient_id)).upper()
            blocked = consent_status in {"REVOKED", "PROFILING_OPT_OUT"}
            if blocked and severity in {"P1", "P2"}:
                # P1/P2 always continue; the override is recorded for audit only.
                self.audit.append(
                    {
                        "action": "CONSENT_OVERRIDE_EMERGENCY_CONTINUED",
                        "incident_id": str(payload.get("incident_id", "")),
                        "patient_id": patient_id,
                        "consent_status": consent_status,
                        "severity": severity,
                    }
                )
            elif blocked:
                raise ConsentRevokedError(f"live elder consent is {consent_status}")

    def issue_actuation_token(
        self,
        *,
        incident_id: str,
        patient_id: str,
        severity: str,
        policy_hash: str,
        ttl_s: int = ACTUATION_TOKEN_TTL_S,
    ) -> tuple[dict[str, Any], str]:
        payload: dict[str, Any] = {
            "incident_id": incident_id,
            "patient_id": patient_id,
            "severity": severity,
            "policy_hash": policy_hash,
            "exp": int(self._now_fn()) + ttl_s,
        }
        signature = sign_payload(self.signer, payload)
        self.audit.append(
            {
                "action": "ACTUATION_TOKEN_ISSUED",
                "incident_id": incident_id,
                "patient_id": patient_id,
                "severity": severity,
                "policy_hash": policy_hash,
                "exp": payload["exp"],
            }
        )
        return payload, signature

    def audit_rejection(self, entry: dict[str, Any]) -> str:
        return self.audit.append(entry)
