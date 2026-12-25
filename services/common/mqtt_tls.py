"""Optional mTLS context for MQTT clients; plain TCP stays the default for local tests."""

from __future__ import annotations

import os
import ssl


def mqtt_tls_context() -> ssl.SSLContext | None:
    ca_file = os.getenv("MQTT_TLS_CA", "")
    if not ca_file:
        return None
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=ca_file)
    cert_file = os.getenv("MQTT_TLS_CERT", "")
    key_file = os.getenv("MQTT_TLS_KEY", "")
    if cert_file and key_file:
        context.load_cert_chain(cert_file, key_file)
    return context
