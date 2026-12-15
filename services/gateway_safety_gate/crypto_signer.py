from __future__ import annotations

import base64
import hashlib
import json
from typing import Any, Protocol, cast

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


class ECDSASigner(Protocol):
    def sign_digest(self, digest: bytes) -> bytes:
        """Sign an already-computed SHA-256 digest and return a DER ECDSA signature."""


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


class ATECC608BPKCS11Signer:
    """PKCS#11-backed ATECC608B signer; python-pkcs11 is imported lazily."""

    def __init__(
        self,
        token_label: str,
        pin: str,
        key_label: str = "arbor-gateway-p256",
        library_path: str = "/usr/lib/softhsm/libsofthsm2.so",
    ) -> None:
        self.token_label = token_label
        self.pin = pin
        self.key_label = key_label
        self.library_path = library_path
        self._session: Any = None
        self._key: Any = None

    def _ensure_session(self) -> None:
        if self._session is not None:
            return
        import pkcs11  # lazy

        lib = pkcs11.lib(self.library_path)
        token = lib.get_token(token_label=self.token_label)
        self._session = token.open(rw=True, user_pin=self.pin)
        self._key = self._session.get_key(
            object_class=pkcs11.constants.ObjectClass.PRIVATE_KEY,
            label=self.key_label,
        )

    def sign_digest(self, digest: bytes) -> bytes:
        import pkcs11  # lazy

        self._ensure_session()
        mechanism = pkcs11.Mechanism(pkcs11.constants.Mechanism.ECDSA)  # type: ignore[attr-defined]
        return bytes(self._key.sign(digest, mechanism=mechanism))


def sign_payload(signer: ECDSASigner, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(canonical_json(payload)).digest()
    return base64.b64encode(signer.sign_digest(digest)).decode("ascii")
