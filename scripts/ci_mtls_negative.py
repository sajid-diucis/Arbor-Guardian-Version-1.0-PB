"""CI driver: the TLS broker admits a valid client cert and refuses everyone else."""

from __future__ import annotations

import asyncio
import os
import ssl
from pathlib import Path

import aiomqtt

CERT_DIR = Path(os.getenv("TLS_CERT_DIR", "ci_keystore/tls"))
HOST = os.getenv("MQTT_HOST", "127.0.0.1")
PORT = int(os.getenv("MQTT_PORT", "8883"))
TOPIC = "ci/tls-admission"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"mTLS admission check failed: {message}")


def tls_context(cert: str | None, key: str | None) -> ssl.SSLContext:
    context = ssl.create_default_context(
        ssl.Purpose.SERVER_AUTH, cafile=str(CERT_DIR / "ca.crt")
    )
    if cert and key:
        context.load_cert_chain(str(CERT_DIR / cert), str(CERT_DIR / key))
    return context


async def round_trip(client: aiomqtt.Client) -> bool:
    await client.subscribe(TOPIC, qos=1)
    await client.publish(TOPIC, payload="admission-check", qos=1)
    try:
        message = await asyncio.wait_for(anext(client.messages), timeout=8)
    except (TimeoutError, aiomqtt.MqttError, OSError):
        return False
    return bytes(message.payload) == b"admission-check"


async def expect_valid() -> None:
    async with aiomqtt.Client(
        hostname=HOST,
        port=PORT,
        tls_context=tls_context("client.crt", "client.key"),
        timeout=10,
    ) as client:
        require(await round_trip(client), "valid client certificate was not admitted")
    print("admitted: valid client certificate")


async def expect_refused(label: str, cert: str | None, key: str | None) -> None:
    refused = False
    try:
        async with aiomqtt.Client(
            hostname=HOST,
            port=PORT,
            tls_context=tls_context(cert, key),
            timeout=5,
        ) as client:
            refused = not await round_trip(client)
    except (aiomqtt.MqttError, OSError, TimeoutError):
        refused = True
    require(refused, f"{label} was admitted but must be refused")
    print(f"refused: {label}")


async def expect_plain_refused() -> None:
    refused = False
    try:
        async with aiomqtt.Client(hostname=HOST, port=1883, timeout=5) as client:
            refused = not await round_trip(client)
    except (aiomqtt.MqttError, OSError, TimeoutError):
        refused = True
    require(refused, "anonymous plain MQTT on 1883 was admitted but must be refused")
    print("refused: anonymous plain MQTT on 1883")


async def main() -> None:
    await expect_valid()
    await expect_refused("no client certificate", None, None)
    await expect_refused(
        "wrong-CA client certificate", "client_wrongca.crt", "client_wrongca.key"
    )
    await expect_refused(
        "expired client certificate", "client_expired.crt", "client_expired.key"
    )
    await expect_plain_refused()
    print("mTLS admission e2e OK: valid admitted; none/wrong/expired/plain refused")


if __name__ == "__main__":
    asyncio.run(main())
