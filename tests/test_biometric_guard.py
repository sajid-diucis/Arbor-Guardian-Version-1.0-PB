from __future__ import annotations

from app.biometric_guard import sanitize
from app.models import SessionMode
from tests.conftest import make_event


def test_raw_acoustic_always_redacted() -> None:
    event = make_event(
        session_mode=SessionMode.ATTENDED_DAYTIME,
        bed_present=False,
    )
    event.biometrics = {"raw_pcm": b"x", "mfcc": [1.0, 2.0], "heart_rate": 72}
    clean, redacted = sanitize(event)
    assert redacted
    assert "raw_pcm" not in clean.biometrics
    assert "mfcc" not in clean.biometrics
    assert clean.biometrics["heart_rate"] == 72


def test_emg_allowed_only_attended_daytime_bed_absent() -> None:
    allowed = make_event(
        session_mode=SessionMode.ATTENDED_DAYTIME, bed_present=False
    )
    allowed.biometrics = {"emg_zygomaticus": 0.1}
    clean, redacted = sanitize(allowed)
    assert not redacted
    assert "emg_zygomaticus" in clean.biometrics

    nocturnal = make_event(session_mode=SessionMode.NOCTURNAL, bed_present=True)
    nocturnal.biometrics = {"emg_zygomaticus": 0.1}
    clean, redacted = sanitize(nocturnal)
    assert redacted
    assert "emg_zygomaticus" not in clean.biometrics


def test_emg_redacted_when_bed_present_even_daytime() -> None:
    event = make_event(
        session_mode=SessionMode.ATTENDED_DAYTIME, bed_present=True
    )
    event.biometrics = {"emg_zygomaticus": 0.1}
    clean, redacted = sanitize(event)
    assert redacted
    assert "emg_zygomaticus" not in clean.biometrics
