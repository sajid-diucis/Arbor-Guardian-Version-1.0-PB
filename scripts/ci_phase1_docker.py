#!/usr/bin/env python3
"""Real-MQTT Phase 1 live-path driver for the Docker CI stack.

Simulated patient clock is carried in each message's `device_ts`; the Stage 1
service only honours it when STAGE1_TEST_CLOCK_FROM_PAYLOAD=1 (set by the CI
compose file, refused by production). Not a hardware test.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import aiomqtt

DHAKA = ZoneInfo("Asia/Dhaka")
CLASSIFIED_TOPIC = "v1/+/+/safety/classified"
TELEMETRY_SUFFIX = "telemetry/canonical"
ACUTE_SUFFIX = "events/acute"
MORNING = 8 * 60 + 50  # 06:50


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    parser.add_argument(
        "--cases",
        default=os.getenv("PHASE1_CASES", "a,b,c,d"),
        help="comma-separated scenario letters",
    )
    return parser.parse_args()


class Phase1Driver:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.seen: list[dict[str, object]] = []
        self._client: aiomqtt.Client | None = None

    def _ts(self, minute: float) -> int:
        night = datetime(2026, 1, 1, 22, 0, tzinfo=DHAKA)
        return int((night + timedelta(minutes=minute)).timestamp())

    async def _publish(self, patient: str, suffix: str, payload: dict[str, object]) -> None:
        if self._client is None:
            raise RuntimeError("MQTT client is not connected")
        payload = {**payload, "device_ts": self._ts(float(payload.pop("minute")))}
        await self._client.publish(
            f"v1/t/{patient}/{suffix}", payload=json.dumps(payload), qos=1
        )

    async def _sleep(self, patient: str) -> None:
        await self._publish(patient, TELEMETRY_SUFFIX, {"minute": 0, "bed_present": True})
        await asyncio.sleep(0.05)
        await self._publish(patient, TELEMETRY_SUFFIX, {"minute": 25, "bed_present": True})
        await asyncio.sleep(0.05)

    async def _away(self, patient: str, start: float, minutes: int) -> None:
        for minute in range(minutes + 1):
            await self._publish(
                patient, TELEMETRY_SUFFIX, {"minute": start + minute, "bed_present": False}
            )
            await asyncio.sleep(0.03)

    def _classified(self, patient: str) -> list[dict[str, object]]:
        return [
            item
            for item in self.seen
            if str(item.get("patient_id")) == patient
            and str(item.get("_topic")).endswith("/safety/classified")
        ]

    async def _case_a(self) -> None:
        patient = "p-a"
        await self._sleep(patient)
        await self._away(patient, 300, 30)
        await asyncio.sleep(0.4)
        found = self._classified(patient)
        severities = {str(item.get("severity")) for item in found}
        codes = {str(item.get("code")) for item in found}
        if "P2_CHECK" not in codes:
            raise RuntimeError(f"[CASE A] missing gentle check in {codes}")
        p1_items = [item for item in found if str(item.get("severity")) == "P1"]
        if not p1_items:
            raise RuntimeError(f"[CASE A] missing P1 in {severities}")
        event_ids = {str(item.get("event_id")) for item in p1_items}
        if len(event_ids) != 1:
            raise RuntimeError(f"[CASE A] expected one P1 event_id, got {event_ids}")
        print("[CASE A] out-of-bed no answer produced one check and one P1")

    async def _case_b(self) -> None:
        patient = "p-b"
        await self._sleep(patient)
        await self._away(patient, MORNING, 60)
        await asyncio.sleep(0.4)
        found = self._classified(patient)
        severities = {str(item.get("severity")) for item in found}
        quiet = [item for item in found if str(item.get("code")) == "MORNING_UP_QUIET"]
        if "P1" in severities:
            raise RuntimeError(f"[CASE B] unexpected P1 in {severities}")
        if len(quiet) != 1:
            raise RuntimeError(f"[CASE B] expected one MORNING_UP_QUIET, got {len(quiet)}")
        print("[CASE B] morning rise stayed quiet with one family notification")

    async def _case_c(self) -> None:
        patient = "p-c"
        await self._sleep(patient)
        await self._publish(patient, TELEMETRY_SUFFIX, {"minute": MORNING, "bed_present": False})
        await asyncio.sleep(0.05)
        await self._publish(
            patient,
            ACUTE_SUFFIX,
            {"minute": MORNING + 5, "bed_present": False, "wristband_sos": True},
        )
        await asyncio.sleep(0.4)
        found = self._classified(patient)
        severities = {str(item.get("severity")) for item in found}
        if "P1" not in severities:
            raise RuntimeError(f"[CASE C] missing P1 in {severities}")
        print("[CASE C] SOS after morning rise stayed P1")

    async def _case_d(self) -> None:
        patient = "p-d"
        await self._sleep(patient)
        await self._away(patient, 200, 30)
        await asyncio.sleep(0.4)
        found = self._classified(patient)
        severities = {str(item.get("severity")) for item in found}
        if "P1" not in severities:
            raise RuntimeError(f"[CASE D] missing P1 in {severities}")
        print("[CASE D] absence produced P1 for offline failover exercise")

    async def run(self) -> int:
        async with aiomqtt.Client(hostname=self.host, port=self.port) as client:
            await client.subscribe(CLASSIFIED_TOPIC, qos=1)
            self._client = client

            async def collect() -> None:
                async for message in client.messages:
                    try:
                        payload = json.loads(message.payload.decode("utf-8"))
                    except json.JSONDecodeError:
                        continue
                    self.seen.append({**payload, "_topic": str(message.topic)})

            listener = asyncio.create_task(collect())
            try:
                for case in self.cases:
                    await getattr(self, f"_case_{case}")()
            finally:
                listener.cancel()
                try:
                    await listener
                except asyncio.CancelledError:
                    pass
        return 0


def main() -> int:
    args = parse_args()
    driver = Phase1Driver(args.host, args.port)
    driver.cases = [case.strip().lower() for case in args.cases.split(",") if case.strip()]
    return asyncio.run(driver.run())


if __name__ == "__main__":
    raise SystemExit(main())
