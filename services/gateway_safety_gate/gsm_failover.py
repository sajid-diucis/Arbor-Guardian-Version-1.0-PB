from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

BANGLA_EMERGENCY_SMS = (
    "Arbor Guardian জরুরি অ্যালার্ট: সাহায্য প্রয়োজন, 999 এ কল করুন। "
    "নিশ্চিত করতে 1 লিখে রিপ্লাই দিন"
)
BANGLA_QUIET_SMS = "Arbor Guardian: আপনার প্রিয়জন সকালে বিছানা ছেড়েছেন, কিন্তু সাড়া দেননি। একবার খোঁজ নিন।"


@dataclass(frozen=True)
class InboundSMS:
    sender: str
    text: str
    timestamp: str


def parse_sms_timestamp(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        try:
            parsed = datetime.strptime(normalized, "%Y/%m/%d %H:%M:%S")
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1]
    return value


def _flush_sms_parsed(current: dict[str, str], messages: list[InboundSMS]) -> None:
    sender = current.get("sender", "").strip()
    text = current.get("text", "")
    if sender and text:
        messages.append(
            InboundSMS(sender=sender, text=text, timestamp=current.get("timestamp", ""))
        )


def parse_gammu_getallsms(stdout: str) -> list[InboundSMS]:
    """Parse `gammu getallsms` output into sender, text and timestamp.

    Handles the one-message-per-line summary format and the key/value block
    format without needing a modem.
    """
    messages: list[InboundSMS] = []
    current: dict[str, str] = {}
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("location ") or low == "sms message":
            _flush_sms_parsed(current, messages)
            current = {}
            continue

        sender_match = re.search(
            "\\bfrom\\s+[\"']?(?P<sender>\\+?[0-9]+)[\"']?",
            line,
            flags=re.IGNORECASE,
        )
        text_match = re.search(
            r"\btext\s*:\s*(?P<text>.*)$", line, flags=re.IGNORECASE
        )
        if sender_match and text_match:
            timestamp_match = re.search(
                r"\bat\s+(?P<ts>.*?)\s+from\b", line, flags=re.IGNORECASE
            )
            messages.append(
                InboundSMS(
                    sender=sender_match.group("sender"),
                    text=_unquote(text_match.group("text")),
                    timestamp=timestamp_match.group("ts") if timestamp_match else "",
                )
            )
            continue

        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = _unquote(value)
        if key in {"number", "from", "sender"}:
            current["sender"] = value
        elif key in {"sent", "received", "date/time", "date"}:
            current["timestamp"] = value
        elif key in {"text", "message"}:
            current["text"] = value
    _flush_sms_parsed(current, messages)
    return messages


class GSMModemDriver(Protocol):
    def send_sms(self, number: str, text: str) -> bool:
        ...

    def place_voice_call(self, number: str) -> bool:
        ...

    def poll_inbound_sms(self) -> list[InboundSMS]:
        ...


class MockGSMDriver:
    def __init__(self) -> None:
        self.sent_sms: list[tuple[str, str]] = []
        self.calls: list[str] = []
        self.inbound: list[InboundSMS] = []

    def send_sms(self, number: str, text: str) -> bool:
        self.sent_sms.append((number, text))
        if text == BANGLA_QUIET_SMS:
            print(f"MOCK_QUIET_SMS {number}", flush=True)
        else:
            print(f"MOCK_GSM_SMS {number}", flush=True)
        return True

    def place_voice_call(self, number: str) -> bool:
        self.calls.append(number)
        print(f"MOCK_GSM_CALL {number}", flush=True)
        return True

    def poll_inbound_sms(self) -> list[InboundSMS]:
        return list(self.inbound)


class GammuSIM7600Driver:
    """SIM7600 via the `gammu` CLI; voice DTMF is never used for ACK."""

    def __init__(self, device: str = "/dev/ttyUSB2") -> None:
        self.device = device

    def _run(self, *args: str, input_text: str | None = None) -> int:
        proc = subprocess.run(  # noqa: S603
            ["gammu", "--device", self.device, *args],  # noqa: S607
            input=input_text,
            capture_output=True,
            check=False,
        )
        return proc.returncode

    def send_sms(self, number: str, text: str) -> bool:
        code = self._run(
            "sendsms", "TEXT", str(number), input_text=text
        )
        return code == 0

    def place_voice_call(self, number: str) -> bool:
        code = self._run("dialvoice", str(number))
        return code == 0

    def poll_inbound_sms(self) -> list[InboundSMS]:
        proc = subprocess.run(  # noqa: S603
            ["gammu", "--device", self.device, "getallsms"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        )
        return parse_gammu_getallsms(proc.stdout)


@dataclass
class GSMFailoverService:
    driver: GSMModemDriver
    tier1_number: str
    tier2_number: str = ""
    authorized_responders: set[str] = field(default_factory=set)
    sms_text: str = BANGLA_EMERGENCY_SMS
    max_contact_attempts: int = 5
    _acked: set[str] = field(default_factory=set)
    _attempts: dict[tuple[str, str, str], int] = field(default_factory=dict)
    _channel_ok: dict[tuple[str, str, str], bool] = field(default_factory=dict)
    _quiet_sent: dict[str, bool] = field(default_factory=dict)
    _consumed_replies: set[tuple[str, str, str]] = field(default_factory=set)

    def dispatch_offline(self, incident_id: str) -> bool:
        """Retry only failed contact/channel pairs, up to max_contact_attempts each."""
        if incident_id in self._acked:
            return False
        ok = False
        for number, channel in self._pending_channels(incident_id):
            if self._dispatch_channel(incident_id, number, channel):
                ok = True
        return ok

    def _pending_channels(self, incident_id: str) -> list[tuple[str, str]]:
        pending: list[tuple[str, str]] = []
        for number in self._contacts():
            for channel in ("sms", "call"):
                key = (incident_id, number, channel)
                if self._channel_ok.get(key, False):
                    continue
                if self._attempts.get(key, 0) >= self.max_contact_attempts:
                    continue
                pending.append((number, channel))
        return pending

    def has_pending_dispatch(self, incident_id: str) -> bool:
        return bool(self._pending_channels(incident_id))

    def _contacts(self) -> list[str]:
        return [number for number in (self.tier1_number, self.tier2_number) if number]

    def _dispatch_channel(self, incident_id: str, number: str, channel: str) -> bool:
        key = (incident_id, number, channel)
        if self._channel_ok.get(key, False):
            return True
        attempts = self._attempts.get(key, 0)
        if attempts >= self.max_contact_attempts:
            return False
        self._attempts[key] = attempts + 1
        if channel == "sms":
            sent = bool(self.driver.send_sms(number, self.sms_text))
        else:
            sent = bool(self.driver.place_voice_call(number))
        if sent:
            self._channel_ok[key] = True
        return sent

    def send_quiet_family_sms(self, incident_id: str) -> bool:
        """Send one non-emergency SMS to the family. Never places a voice call."""
        if self._quiet_sent.get(incident_id, False):
            return True
        if not self.tier1_number:
            return False
        ok = bool(self.driver.send_sms(self.tier1_number, BANGLA_QUIET_SMS))
        if ok:
            self._quiet_sent[incident_id] = True
        return ok

    def _send_alert_sms(self) -> bool:
        ok = False
        if self.tier1_number:
            ok = bool(self.driver.send_sms(self.tier1_number, self.sms_text)) or ok
        if self.tier2_number:
            ok = bool(self.driver.send_sms(self.tier2_number, self.sms_text)) or ok
        return ok

    def _place_voice_calls(self) -> bool:
        ok = False
        if self.tier1_number:
            ok = bool(self.driver.place_voice_call(self.tier1_number)) or ok
        if self.tier2_number:
            ok = bool(self.driver.place_voice_call(self.tier2_number)) or ok
        return ok

    def redial(self, incident_id: str) -> bool:
        if incident_id in self._acked:
            return False
        self._place_voice_calls()
        return True

    def handle_inbound_sms(
        self,
        sender: str,
        text: str,
        incident_id: str,
        *,
        received_at: str = "",
        incident_created_at: str = "",
    ) -> bool:
        """ACK only from a fresh, single-use reply: newer than the incident."""
        if sender not in self.authorized_responders or text.strip() != "1":
            return False
        received = parse_sms_timestamp(received_at)
        created = parse_sms_timestamp(incident_created_at)
        if received is None or created is None or received <= created:
            return False
        reply_key = (sender, received_at.strip(), text.strip())
        if reply_key in self._consumed_replies:
            return False
        self._consumed_replies.add(reply_key)
        self._acked.add(incident_id)
        return True

    def poll_inbound_once_for(
        self,
        incident_ids: list[str],
        *,
        incident_created_at: dict[str, str] | None = None,
    ) -> bool:
        created_map = incident_created_at or {}
        for message in self.driver.poll_inbound_sms():
            for incident_id in incident_ids:
                if self.handle_inbound_sms(
                    message.sender,
                    message.text,
                    incident_id,
                    received_at=message.timestamp,
                    incident_created_at=created_map.get(incident_id, ""),
                ):
                    return True
        return False

    def ack(self, incident_id: str) -> None:
        self._acked.add(incident_id)
