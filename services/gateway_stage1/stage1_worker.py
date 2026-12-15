from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

import aiomqtt
from policy_engine import AlertDetail, GatewayState, PolicyEngine

TOPIC_TELEMETRY = "v1/+/+/telemetry/canonical"
TOPIC_ACUTE = "v1/+/+/events/acute"
TOPIC_LWT = "v1/+/+/lwt"


class Stage1Worker:
    """MQTT Stage 1 worker with a 60s heartbeat dead-man's switch (180s to advisory)."""

    def __init__(
        self,
        policy_hash: str | None = None,
        *,
        hb_interval_s: float = 60.0,
        missed_limit: int = 3,
    ) -> None:
        self.policy_hash = policy_hash or os.getenv("SAFETY_POLICY_HASH") or "sha256:dev"
        self.engine = PolicyEngine(self.policy_hash)
        self.hb_interval_s = hb_interval_s
        self.missed_limit = missed_limit
        self._last_seen: dict[str, float] = {}
        self._mini_ups: dict[str, bool] = {}

    def record_heartbeat(self, hub_id: str, *, mini_ups_on: bool, now: float) -> None:
        self._last_seen[hub_id] = now
        self._mini_ups[hub_id] = mini_ups_on

    def check_deadman(self, now: float) -> list[dict[str, Any]]:
        threshold = self.hb_interval_s * self.missed_limit
        advisories: list[dict[str, Any]] = []
        for hub_id, last_seen in list(self._last_seen.items()):
            if now - last_seen >= threshold:
                cause = (
                    "MAINS_POWER_OUTAGE"
                    if self._mini_ups.get(hub_id)
                    else "WAN_OUTAGE"
                )
                advisories.append(
                    {
                        "code": "HUB_OFFLINE_ADVISORY",
                        "hub_id": hub_id,
                        "cause": cause,
                        "missed_seconds": now - last_seen,
                        "policy_hash": self.policy_hash,
                    }
                )
        return advisories

    def battery_advisory(self, hub_id: str, battery_pct: float) -> dict[str, Any] | None:
        if battery_pct >= 15.0:
            return None
        return {
            "code": "BAND_LOW_BATTERY_ADVISORY",
            "hub_id": hub_id,
            "battery_pct": battery_pct,
            "policy_hash": self.policy_hash,
        }

    def on_telemetry(
        self, tenant: str, patient: str, payload: dict[str, Any]
    ) -> AlertDetail | None:
        data = payload.get("data", payload)
        state = GatewayState(
            device_id=f"{tenant}/{patient}",
            bed_present=bool(data.get("bed_present", False)),
            session_mode=str(data.get("session_mode", "ATTENDED_DAYTIME")),
            wristband_sos=bool(data.get("wristband_sos", False)),
            wristband_fall_detected=bool(data.get("wristband_fall_detected", False)),
            acoustic_event=str(data.get("acoustic_event", "none")),
            acoustic_impact=bool(data.get("acoustic_impact", False)),
            post_impact_stillness_s=float(data.get("post_impact_stillness_s", 0.0)),
            vocal_distress_s=float(data.get("vocal_distress_s", 0.0)),
            bangla_help_kws=bool(data.get("bangla_help_kws", False)),
            dt_min=float(data.get("dt_min", 0.0)),
            t_i95_min=float(data.get("t_i95_min", 15.0)),
            p2_check_answered=bool(data.get("p2_check_answered", False)),
            emg_contact_ok=bool(data.get("emg_contact_ok", False)),
            emg_distress_prob=float(data.get("emg_distress_prob", 0.0)),
            emg_distress_duration_s=float(data.get("emg_distress_duration_s", 0.0)),
            temp_c=float(data.get("temp_c", 28.0)),
            humidity_pct=(
                float(data["humidity_pct"]) if data.get("humidity_pct") is not None else None
            ),
            seven_day_norm_c=float(data.get("seven_day_norm_c", 28.0)),
            cusum_p4_trigger=bool(data.get("cusum_p4_trigger", False)),
        )
        return self.engine.classify(state)

    def envelope(self, alert: AlertDetail) -> dict[str, Any]:
        return {
            "severity": alert.severity,
            "code": alert.code,
            "reason": alert.reason,
            "policy_hash": self.policy_hash,
            "voice": alert.voice,
            "sms": alert.sms,
        }

    async def run(self) -> None:
        host = os.getenv("MQTT_HOST", "localhost")
        port = int(os.getenv("MQTT_PORT", "1883"))
        topics = [TOPIC_TELEMETRY, TOPIC_ACUTE, TOPIC_LWT]
        async with aiomqtt.Client(hostname=host, port=port) as client:
            for topic in topics:
                await client.subscribe(topic)
            monitor = asyncio.create_task(self._heartbeat_monitor(client))
            try:
                async for message in client.messages:
                    topic = str(message.topic)
                    raw = message.payload.decode("utf-8", errors="replace")
                    parts = topic.split("/")
                    if len(parts) >= 2:
                        await self._dispatch(client, parts[1], parts[2], raw)
                    if topic.startswith("v1/") and topic.endswith("/telemetry/canonical"):
                        data = json.loads(raw)
                        self.record_heartbeat(
                            f"{parts[1]}/{parts[2]}",
                            mini_ups_on=bool(data.get("mini_ups_on", False)),
                            now=time.monotonic(),
                        )
            finally:
                monitor.cancel()

    async def _dispatch(
        self, client: aiomqtt.Client, tenant: str, patient: str, raw: str
    ) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        alert = self.on_telemetry(tenant, patient, payload)
        if alert is not None:
            topic = f"v1/{tenant}/{patient}/safety/classified"
            await client.publish(topic, payload=json.dumps(self.envelope(alert)), qos=1)

    async def _heartbeat_monitor(self, client: aiomqtt.Client) -> None:
        while True:
            await asyncio.sleep(self.hb_interval_s)
            for advisory in self.check_deadman(time.monotonic()):
                hub_id = advisory["hub_id"]
                tenant, patient = hub_id.split("/", 1)
                await client.publish(
                    f"v1/{tenant}/{patient}/safety/classified",
                    payload=json.dumps(advisory),
                    qos=1,
                )


async def main() -> None:
    await Stage1Worker().run()


if __name__ == "__main__":
    asyncio.run(main())
