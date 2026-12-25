from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiomqtt

_SERVICES_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICES_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICES_ROOT))

from bathroom_time import LearnedBathroomTime  # noqa: E402
from ble_sos import TOPIC_BLE_SOS, BleSosFrame, BleSosReceiver  # noqa: E402
from common.bedside_voice import FINE_INTENT, P2CheckVoiceDialog  # noqa: E402
from common.envelope import SafetyEnvelope  # noqa: E402
from common.mqtt_tls import mqtt_tls_context  # noqa: E402
from policy_engine import AlertDetail, GatewayState, PolicyEngine  # noqa: E402
from sleep_session import SleepSessionTracker  # noqa: E402

TOPIC_TELEMETRY = "v1/+/+/telemetry/canonical"
TOPIC_ACUTE = "v1/+/+/events/acute"
TOPIC_LWT = "v1/+/+/lwt"
TOPIC_P2_CHECK_ANSWER = "v1/+/+/safety/p2_check_answer"
TICK_INTERVAL_S = 15.0
P2_RECHECK_AFTER_MIN = 20.0
P2_RECHECK_ESCALATE_AFTER_MIN = 10.0
ACUTE_EVENT_TYPES = frozenset(
    {"sos", "fall_detected", "bangla_help_kws", "acoustic_impact", "vocal_distress"}
)


class Stage1Worker:
    """MQTT Stage 1 worker: deterministic rules + gateway-side absence timer."""

    def __init__(
        self,
        policy_hash: str | None = None,
        *,
        hb_interval_s: float = 60.0,
        missed_limit: int = 3,
        session_tracker: SleepSessionTracker | None = None,
        gateway_id: str | None = None,
        default_timezone: str = "Asia/Dhaka",
        bathroom_db_path: str | None = None,
    ) -> None:
        self.policy_hash = policy_hash or os.getenv("SAFETY_POLICY_HASH") or "sha256:dev"
        self.gateway_id = gateway_id or os.getenv("GATEWAY_ID") or "gateway-main"
        self.default_timezone = default_timezone or os.getenv("PERSON_TIMEZONE", "Asia/Dhaka")
        self.engine = PolicyEngine(self.policy_hash)
        self.hb_interval_s = hb_interval_s
        self.missed_limit = missed_limit
        self._last_seen: dict[str, float] = {}
        self._mini_ups: dict[str, bool] = {}
        self._seq_no: dict[str, int] = {}
        self._last_accepted_seq: dict[str, int] = {}
        self._acute_episodes: dict[str, tuple[str, float]] = {}
        self._acute_group_window_s = 30.0
        self.sessions: SleepSessionTracker = session_tracker or SleepSessionTracker()
        self.bathroom_time = LearnedBathroomTime(
            bathroom_db_path or os.getenv("STAGE1_BATHROOM_DB", ":memory:")
        )
        self._episode_p1: set[str] = set()
        self._episode_fine: set[str] = set()
        self._last_sim_now: dict[str, datetime] = {}
        self.ble_sos = BleSosReceiver(self)
        self._test_clock_from_payload = os.getenv("STAGE1_TEST_CLOCK_FROM_PAYLOAD", "") == "1"
        if self._test_clock_from_payload and os.getenv("SAFETY_ENV", "") == "production":
            raise RuntimeError("STAGE1_TEST_CLOCK_FROM_PAYLOAD is forbidden in production")

    def _hub_key(self, tenant: str, patient: str) -> str:
        return f"{tenant}/{patient}"

    def _next_seq_no(self, key: str) -> int:
        value = self._seq_no.get(key, 0) + 1
        self._seq_no[key] = value
        return value

    def _is_acute_payload(self, data: dict[str, Any]) -> bool:
        severity = str(data.get("severity", "")).upper()
        event_type = str(data.get("event_type", "")).lower()
        return severity in {"P1", "P2"} or event_type in ACUTE_EVENT_TYPES

    def _stale_routine(self, payload: dict[str, Any]) -> tuple[bool, str]:
        # A routine message older than the last accepted one from the same device
        # must not change bed state or timers: a delayed "in bed" cannot close an
        # absence episode and restart the P2/P1 clock. Acute messages always pass.
        data = payload.get("data", payload)
        device_id = str(data.get("device_id", "bedroom-node-001"))
        seq_raw = data.get("seq_no")
        if seq_raw is None or self._is_acute_payload(data):
            return False, device_id
        try:
            seq_no = int(seq_raw)
        except (TypeError, ValueError):
            return False, device_id
        last = self._last_accepted_seq.get(device_id)
        if last is not None and seq_no < last:
            return True, device_id
        self._last_accepted_seq[device_id] = seq_no if last is None else max(last, seq_no)
        return False, device_id

    def record_heartbeat(self, hub_id: str, *, mini_ups_on: bool, now: float) -> None:
        self._last_seen[hub_id] = now
        self._mini_ups[hub_id] = mini_ups_on

    def check_deadman(self, now: float) -> list[dict[str, Any]]:
        threshold = self.hb_interval_s * self.missed_limit
        advisories: list[dict[str, Any]] = []
        for hub_id, last_seen in list(self._last_seen.items()):
            if now - last_seen >= threshold:
                cause = "MAINS_POWER_OUTAGE" if self._mini_ups.get(hub_id) else "WAN_OUTAGE"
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

    def _parse_state(
        self, tenant: str, patient: str, payload: dict[str, Any], now: datetime | None
    ) -> tuple[GatewayState, str]:
        data = payload.get("data", payload)
        key = self._hub_key(tenant, patient)
        now = now or self._now_local()
        raw_bed = data.get("bed_present")
        if isinstance(raw_bed, bool):
            bed_present = raw_bed
        else:
            known = self.sessions.known_bed_present(key)
            bed_present = known if known is not None else False
        prior = self.sessions.current(key)
        if prior.state == "ABSENT" and bed_present:
            episode_id = prior.event_id
            morning_departure = prior.morning_departure
            minutes_absent = self.sessions.close_episode(key, now)
            if minutes_absent:
                self.engine.update_t_i95(minutes_absent, key)
                reached_p1 = episode_id in self._episode_p1
                answered_fine = episode_id in self._episode_fine
                if not morning_departure and (not reached_p1 or answered_fine):
                    self.bathroom_time.record_trip(key, minutes_absent)
            self._episode_p1.discard(episode_id)
            self._episode_fine.discard(episode_id)
            self.engine.reset_episode(key)

        self.sessions.observe(key, bed_present, now)
        session = self.sessions.current(key)
        dt_min = self.sessions.dt_minutes(key, now) if session.state == "ABSENT" else 0.0
        device_id = str(data.get("device_id", "bedroom-node-001"))
        learned_t = self.bathroom_time.learned_minutes(key)
        state = GatewayState(
            device_id=key,
            bed_present=bed_present,
            session_mode=str(data.get("session_mode", "ATTENDED_DAYTIME")),
            wristband_sos=bool(data.get("wristband_sos", False)),
            wristband_fall_detected=bool(data.get("wristband_fall_detected", False)),
            acoustic_event=str(data.get("acoustic_event", "none")),
            acoustic_impact=bool(data.get("acoustic_impact", False)),
            post_impact_stillness_s=float(data.get("post_impact_stillness_s", 0.0)),
            vocal_distress_s=float(data.get("vocal_distress_s", 0.0)),
            bangla_help_kws=bool(data.get("bangla_help_kws", False)),
            dt_min=dt_min,
            t_i95_min=float(data.get("t_i95_min", learned_t)),
            p2_check_answered=session.p2_check_answered,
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
        return state, device_id

    def _now_local(self) -> datetime:
        return datetime.now(ZoneInfo(self.default_timezone))

    def _ticker_now(self, key: str) -> datetime:
        if self._test_clock_from_payload:
            sim_now = self._last_sim_now.get(key)
            if sim_now is not None:
                return sim_now
        return self._now_local()

    def _payload_now(self, payload: dict[str, Any]) -> datetime | None:
        if not self._test_clock_from_payload:
            return None
        raw_ts = payload.get("device_ts")
        if raw_ts is None:
            return None
        return datetime.fromtimestamp(float(raw_ts), tz=ZoneInfo(self.default_timezone))

    def on_telemetry(
        self, tenant: str, patient: str, payload: dict[str, Any]
    ) -> AlertDetail | None:
        return self._classify(tenant, patient, payload, self._now_local())

    def handle_bedside_answer(
        self, tenant: str, patient: str, response_intent: str, now_s: float | None = None
    ) -> str:
        key = self._hub_key(tenant, patient)
        now_s = float(now_s or time.time())
        dialog = P2CheckVoiceDialog()
        prompt = dialog.start(key, now_s)
        decision = dialog.evaluate(prompt, now_s + 0.001, response_intent)
        if decision.outcome == "P2_CHECK_RESOLVED":
            session = self.sessions.current(key)
            self.sessions.set_p2_check_answered(key)
            if response_intent == FINE_INTENT and session.event_id:
                self._episode_fine.add(session.event_id)
            if session.state == "ABSENT" and not session.morning_departure:
                self.sessions.plan_p2_recheck(
                    key, self._now_local() + timedelta(minutes=P2_RECHECK_AFTER_MIN)
                )
        return decision.outcome

    async def _handle_answer_message(
        self, client: aiomqtt.Client, tenant: str, patient: str, response_intent: str
    ) -> None:
        outcome = self.handle_bedside_answer(tenant, patient, response_intent)
        if outcome != "ESCALATE_P1":
            return
        key = self._hub_key(tenant, patient)
        session = self.sessions.current(key)
        event_id = session.event_id or self.alert_event_id(tenant, patient, "P2_CHECK_ANSWER")
        _, device_id = self._parse_state(tenant, patient, {"bed_present": False}, self._now_local())
        alert = AlertDetail(
            "P1",
            "P1_ESCALATION",
            "bedside check escalated from spoken HELP",
            self.policy_hash,
            voice=True,
            sms=True,
        )
        self._note_p1_episode(key, alert)
        await self._publish_envelope(client, tenant, patient, device_id, alert, event_id=event_id)

    async def _handle_ble_sos(
        self, client: aiomqtt.Client, tenant: str, patient: str, raw: str
    ) -> None:
        try:
            frame = BleSosFrame.model_validate_json(raw)
        except ValueError:
            return
        outcome = self.ble_sos.handle_sos(tenant, patient, frame.device_id, frame.counter)
        await client.publish(
            f"v1/{tenant}/{patient}/ble/sos_ack",
            payload=json.dumps(outcome.ack, separators=(",", ":")),
            qos=1,
        )
        if outcome.alert is not None:
            await self._publish_envelope(
                client, tenant, patient, outcome.device_id, outcome.alert
            )

    def _note_p1_episode(self, key: str, alert: AlertDetail | None) -> None:
        if alert is not None and alert.severity == "P1":
            event_id = self.sessions.current(key).event_id
            if event_id:
                self._episode_p1.add(event_id)

    def _classify(
        self, tenant: str, patient: str, payload: dict[str, Any], now: datetime | None
    ) -> AlertDetail | None:
        alert = self._decide(tenant, patient, payload, now)[0]
        self._note_p1_episode(self._hub_key(tenant, patient), alert)
        return alert

    def _decide(
        self, tenant: str, patient: str, payload: dict[str, Any], now: datetime | None
    ) -> tuple[AlertDetail | None, str]:
        effective_now = now or self._now_local()
        stale, device_id = self._stale_routine(payload)
        if stale:
            return None, device_id
        state, device_id = self._parse_state(tenant, patient, payload, effective_now)
        key = self._hub_key(tenant, patient)
        session = self.sessions.current(key)
        generic = self.engine.classify(state, effective_now)
        if session.state == "ABSENT" and not session.morning_departure:
            if session.p2_recheck_at is not None and effective_now >= session.p2_recheck_at:
                self.sessions.begin_p2_recheck(key, effective_now)
                if self.engine.has_acute_signal(state):
                    return generic, device_id
                return AlertDetail(
                    "P2",
                    "P2_CHECK",
                    "re-check after the bedside check was answered",
                    self.policy_hash,
                    voice=False,
                    sms=False,
                ), device_id
            if session.second_check_at is not None:
                if self.engine.has_acute_signal(state):
                    return generic, device_id
                if effective_now >= session.second_check_at + timedelta(
                    minutes=P2_RECHECK_ESCALATE_AFTER_MIN
                ):
                    self.sessions.clear_p2_recheck(key)
                    return AlertDetail(
                        "P1",
                        "P1_ESCALATION",
                        "no answer after the second bedside check",
                        self.policy_hash,
                        voice=True,
                        sms=True,
                    ), device_id
                return None, device_id
        return self._apply_morning_rule(tenant, patient, state, generic), device_id

    def _apply_morning_rule(
        self,
        tenant: str,
        patient: str,
        state: GatewayState,
        alert: AlertDetail | None,
    ) -> AlertDetail | None:
        if alert is None:
            return None
        session = self.sessions.current(self._hub_key(tenant, patient))
        if session.state == "ABSENT" and session.morning_departure:
            if alert.severity == "P1":
                if self.engine.has_acute_signal(state):
                    return alert
                if session.morning_notified:
                    return None
                self.sessions.mark_morning_notified(self._hub_key(tenant, patient))
                return AlertDetail(
                    "P4",
                    "MORNING_UP_QUIET",
                    "morning rise was not acknowledged; family notified quietly",
                    self.policy_hash,
                    voice=False,
                    sms=True,
                )
            if alert.code == "P2_CHECK":
                return AlertDetail(
                    "P2",
                    "P2_CHECK",
                    "morning rise check: are you up for the day?",
                    self.policy_hash,
                    voice=False,
                    sms=False,
                )
        return alert

    def alert_event_id(self, tenant: str, patient: str, cause: str | None = None) -> str:
        key = self._hub_key(tenant, patient)
        session = self.sessions.current(key)
        if session.event_id:
            return session.event_id
        if cause:
            episode_key = f"{key}:{cause}"
            existing = self._acute_episodes.get(episode_key)
            now = time.monotonic()
            if existing is not None and now - existing[1] <= self._acute_group_window_s:
                return existing[0]
            event_id = uuid.uuid4().hex
            self._acute_episodes[episode_key] = (event_id, now)
            return event_id
        return uuid.uuid4().hex

    def envelope(
        self,
        alert: AlertDetail,
        *,
        tenant: str,
        patient: str,
        device_id: str,
        event_id: str | None = None,
        now_s: float | None = None,
    ) -> dict[str, Any]:
        key = self._hub_key(tenant, patient)
        env = SafetyEnvelope(
            event_id=event_id or self.alert_event_id(tenant, patient, alert.code),
            tenant_id=tenant,
            patient_id=patient,
            device_id=device_id,
            gateway_id=self.gateway_id,
            severity=alert.severity,
            code=alert.code,
            reason=alert.reason,
            policy_hash=self.policy_hash,
            device_ts=now_s if now_s is not None else time.time(),
            seq_no=self._next_seq_no(key),
        )
        return env.model_dump(mode="json")

    def classify_error(self, tenant: str, patient: str) -> dict[str, Any] | None:
        return None

    async def _publish_envelope(
        self,
        client: aiomqtt.Client,
        tenant: str,
        patient: str,
        device_id: str,
        alert: AlertDetail,
        event_id: str | None = None,
    ) -> None:
        payload = self.envelope(
            alert,
            tenant=tenant,
            patient=patient,
            device_id=device_id,
            event_id=event_id,
        )
        await client.publish(
            f"v1/{tenant}/{patient}/safety/classified",
            payload=json.dumps(payload, separators=(",", ":")),
            qos=1,
        )

    async def run(self) -> None:
        host = os.getenv("MQTT_HOST", "localhost")
        port = int(os.getenv("MQTT_PORT", "1883"))
        topics = [TOPIC_TELEMETRY, TOPIC_ACUTE, TOPIC_LWT, TOPIC_P2_CHECK_ANSWER, TOPIC_BLE_SOS]
        async with aiomqtt.Client(
            hostname=host, port=port, tls_context=mqtt_tls_context()
        ) as client:
            for topic in topics:
                await client.subscribe(topic)
            monitor = asyncio.create_task(self._heartbeat_monitor(client))
            ticker = asyncio.create_task(self._session_ticker(client))
            try:
                async for message in client.messages:
                    topic = str(message.topic)
                    raw = message.payload.decode("utf-8", errors="replace")
                    parts = topic.split("/")
                    if topic.endswith("/ble/sos"):
                        if len(parts) >= 3:
                            await self._handle_ble_sos(client, parts[1], parts[2], raw)
                        continue
                    if topic.endswith("/safety/p2_check_answer"):
                        try:
                            answer = json.loads(raw)
                            await self._handle_answer_message(
                                client,
                                parts[1],
                                parts[2],
                                str(answer.get("response_intent", "NONE")),
                            )
                        except json.JSONDecodeError:
                            pass
                        continue
                    if len(parts) >= 2:
                        await self._dispatch(client, parts[1], parts[2], raw)
                    if topic.startswith("v1/") and topic.endswith("/telemetry/canonical"):
                        try:
                            data = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        self.record_heartbeat(
                            self._hub_key(parts[1], parts[2]),
                            mini_ups_on=bool(data.get("mini_ups_on", False)),
                            now=time.monotonic(),
                        )
            finally:
                monitor.cancel()
                ticker.cancel()

    async def _dispatch(
        self, client: aiomqtt.Client, tenant: str, patient: str, raw: str
    ) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        sim_now = self._payload_now(payload)
        effective_now = sim_now or self._now_local()
        if sim_now is not None:
            self._last_sim_now[self._hub_key(tenant, patient)] = sim_now
        alert, device_id = self._decide(tenant, patient, payload, effective_now)
        self._note_p1_episode(self._hub_key(tenant, patient), alert)
        if alert is not None:
            await self._publish_envelope(client, tenant, patient, device_id, alert)

    async def _session_ticker(self, client: aiomqtt.Client) -> None:
        while True:
            await asyncio.sleep(TICK_INTERVAL_S)
            for key in list(self.sessions._sessions):
                tenant, patient = key.split("/", 1)
                session = self.sessions.current(key)
                if session.state != "ABSENT" or session.event_id in {"", None}:
                    continue
                payload: dict[str, Any] = {"bed_present": False}
                alert, device_id = self._decide(
                    tenant, patient, payload, self._ticker_now(key)
                )
                self._note_p1_episode(key, alert)
                if alert is not None:
                    await self._publish_envelope(
                        client, tenant, patient, device_id, alert, event_id=session.event_id
                    )

    async def _heartbeat_monitor(self, client: aiomqtt.Client) -> None:
        while True:
            await asyncio.sleep(self.hb_interval_s)
            for advisory in self.check_deadman(time.monotonic()):
                hub_id = advisory["hub_id"]
                tenant, patient = hub_id.split("/", 1)
                await client.publish(
                    f"v1/{tenant}/{patient}/safety/classified",
                    payload=json.dumps(advisory, separators=(",", ":")),
                    qos=1,
                )


async def main() -> None:
    await Stage1Worker().run()


if __name__ == "__main__":
    asyncio.run(main())
