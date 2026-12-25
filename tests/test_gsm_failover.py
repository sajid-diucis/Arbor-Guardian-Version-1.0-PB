from __future__ import annotations

import sys
from pathlib import Path

GATE = Path(__file__).resolve().parents[1] / "services" / "gateway_safety_gate"
sys.path.insert(0, str(GATE))

from gsm_failover import (  # noqa: E402
    GammuSIM7600Driver,
    GSMFailoverService,
    InboundSMS,
    MockGSMDriver,
    parse_gammu_getallsms,
)

INLINE_SAMPLE = (
    'SMS 0 (unread) at 2026/12/25 10:00:00 from "+8801712345678" '
    'text: "আমি ঠিক আছি"\n'
    'SMS 1 (unread) at 2026/12/25 10:05:00 from "+8801987654321" text: "1"\n'
)


def test_gammu_parser_reads_bangla_text_sender_and_time() -> None:
    parsed = parse_gammu_getallsms(INLINE_SAMPLE)
    assert len(parsed) == 2
    assert parsed[0].sender == "+8801712345678"
    assert parsed[0].text == "আমি ঠিক আছি"
    assert parsed[0].timestamp == "2026/12/25 10:00:00"
    assert parsed[1].sender == "+8801987654321"
    assert parsed[1].text == "1"


def test_gammu_parser_reads_key_value_block_output() -> None:
    block = (
        'Location 1, folder "Inbox", SIM memory, Inbox folder\n'
        "SMS message\n"
        "Sent                : 2026/12/25 10:00:00\n"
        'Number              : "+8801712345678"\n'
        'Text                : "আমি ঠিক আছি"\n'
        'Location 2, folder "Inbox", SIM memory, Inbox folder\n'
        "SMS message\n"
        "Sent                : 2026/12/25 10:05:00\n"
        'Number              : "+8801987654321"\n'
        'Text                : "1"\n'
    )
    parsed = parse_gammu_getallsms(block)
    assert [item.text for item in parsed] == ["আমি ঠিক আছি", "1"]
    assert [item.sender for item in parsed] == ["+8801712345678", "+8801987654321"]


def test_poll_inbound_sms_uses_parsed_fields(monkeypatch) -> None:
    class Proc:
        returncode = 0
        stdout = INLINE_SAMPLE
        stderr = ""

    monkeypatch.setattr("gsm_failover.subprocess.run", lambda *a, **k: Proc())
    driver = GammuSIM7600Driver()
    parsed = driver.poll_inbound_sms()
    assert len(parsed) == 2
    assert parsed[0].sender == "+8801712345678"
    assert parsed[0].text == "আমি ঠিক আছি"


def test_unknown_sender_reply_1_is_ignored() -> None:
    service = GSMFailoverService(
        MockGSMDriver(),
        tier1_number="+8801",
        authorized_responders={"+8801712345678"},
    )
    assert not service.handle_inbound_sms("+8801987654321", "1", "inc-1")
    assert "inc-1" not in service._acked


def test_approved_sender_reply_1_acknowledges_polled_message() -> None:
    driver = MockGSMDriver()
    driver.inbound = parse_gammu_getallsms(INLINE_SAMPLE)
    service = GSMFailoverService(
        driver,
        tier1_number="+8801",
        authorized_responders={"+8801712345678"},
    )
    assert not service.poll_inbound_once_for(
        ["inc-1"], incident_created_at={"inc-1": "2026-12-25 10:07:00"}
    )
    driver.inbound = [
        InboundSMS("+8801712345678", "1", "2026/12/25 10:10:00")
    ]
    assert service.poll_inbound_once_for(
        ["inc-1"], incident_created_at={"inc-1": "2026-12-25 10:07:00"}
    )
    assert "inc-1" in service._acked


def test_stored_old_reply_does_not_acknowledge_new_incident() -> None:
    driver = MockGSMDriver()
    driver.inbound = [InboundSMS("+8801712345678", "1", "2026-12-25 10:10:00")]
    service = GSMFailoverService(
        driver,
        tier1_number="+8801",
        authorized_responders={"+8801712345678"},
    )
    assert service.poll_inbound_once_for(
        ["inc-old"], incident_created_at={"inc-old": "2026-12-25 10:00:00"}
    )
    assert not service.poll_inbound_once_for(
        ["inc-new"], incident_created_at={"inc-new": "2026-12-25 11:00:00"}
    )
    assert "inc-new" not in service._acked


def test_reply_is_used_only_once() -> None:
    driver = MockGSMDriver()
    driver.inbound = [InboundSMS("+8801712345678", "1", "2026-12-25 10:10:00")]
    service = GSMFailoverService(
        driver,
        tier1_number="+8801",
        authorized_responders={"+8801712345678"},
    )
    created = {"inc-1": "2026-12-25 10:00:00", "inc-2": "2026-12-25 10:05:00"}
    assert service.poll_inbound_once_for(["inc-1"], incident_created_at=created)
    assert not service.poll_inbound_once_for(["inc-2"], incident_created_at=created)
    assert "inc-2" not in service._acked


def test_reply_without_timestamps_fails_closed() -> None:
    driver = MockGSMDriver()
    service = GSMFailoverService(
        driver,
        tier1_number="+8801",
        authorized_responders={"+8801712345678"},
    )
    assert not service.handle_inbound_sms("+8801712345678", "1", "inc-1")
    assert not service.handle_inbound_sms(
        "+8801712345678", "1", "inc-1", received_at="2026-12-25 10:10:00"
    )
    assert not service.handle_inbound_sms(
        "+8801712345678",
        "1",
        "inc-1",
        received_at="not-a-date",
        incident_created_at="2026-12-25 10:00:00",
    )
    assert "inc-1" not in service._acked


def test_reply_equal_to_incident_time_is_rejected() -> None:
    driver = MockGSMDriver()
    service = GSMFailoverService(
        driver,
        tier1_number="+8801",
        authorized_responders={"+8801712345678"},
    )
    assert not service.handle_inbound_sms(
        "+8801712345678",
        "1",
        "inc-1",
        received_at="2026-12-25T10:00:00+00:00",
        incident_created_at="2026-12-25T10:00:00+00:00",
    )
    assert service.handle_inbound_sms(
        "+8801712345678",
        "1",
        "inc-1",
        received_at="2026-12-25T10:00:01+00:00",
        incident_created_at="2026-12-25T10:00:00+00:00",
    )


def test_stored_reply_with_unreadable_time_never_acks() -> None:
    driver = MockGSMDriver()
    driver.inbound = [InboundSMS("+8801712345678", "1", "sms-ts")]
    service = GSMFailoverService(
        driver,
        tier1_number="+8801",
        authorized_responders={"+8801712345678"},
    )
    assert not service.poll_inbound_once_for(
        ["inc-1"], incident_created_at={"inc-1": "2026-12-25 10:00:00"}
    )
    assert "inc-1" not in service._acked
