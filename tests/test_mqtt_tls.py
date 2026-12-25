from __future__ import annotations

import ssl
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from common.mqtt_tls import mqtt_tls_context  # noqa: E402


def write_cert(tmp_path: Path) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "unit-test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "client.crt"
    key_path = tmp_path / "client.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


def test_plain_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MQTT_TLS_CA", raising=False)
    assert mqtt_tls_context() is None


def test_ca_only_verifies_server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cert_path, _ = write_cert(tmp_path)
    monkeypatch.setenv("MQTT_TLS_CA", str(cert_path))
    monkeypatch.delenv("MQTT_TLS_CERT", raising=False)
    monkeypatch.delenv("MQTT_TLS_KEY", raising=False)
    context = mqtt_tls_context()
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_client_chain_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cert_path, key_path = write_cert(tmp_path)
    monkeypatch.setenv("MQTT_TLS_CA", str(cert_path))
    monkeypatch.setenv("MQTT_TLS_CERT", str(cert_path))
    monkeypatch.setenv("MQTT_TLS_KEY", str(key_path))
    context = mqtt_tls_context()
    assert context is not None
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_missing_ca_file_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MQTT_TLS_CA", str(tmp_path / "absent.crt"))
    with pytest.raises(OSError):
        mqtt_tls_context()


def test_corrupt_ca_file_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bad_ca = tmp_path / "bad.crt"
    bad_ca.write_text("not a certificate", encoding="utf-8")
    monkeypatch.setenv("MQTT_TLS_CA", str(bad_ca))
    with pytest.raises(ssl.SSLError):
        mqtt_tls_context()
