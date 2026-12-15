from __future__ import annotations

from copy import deepcopy

from app.models import SessionMode, TelemetryEvent

_RAW_ACOUSTIC_KEYS = frozenset(
    {"raw_pcm", "pcm_audio", "pcm", "wav", "mfcc", "mfccs", "spectrogram"}
)


def _emg_allowed(event: TelemetryEvent) -> bool:
    return event.session_mode == SessionMode.ATTENDED_DAYTIME and event.bed_present is False


def _scrub_fields(fields: dict[str, object], emg_allowed: bool) -> bool:
    redacted = False
    for key in list(fields):
        if key.startswith("emg_") and not emg_allowed:
            del fields[key]
            redacted = True
        elif key in _RAW_ACOUSTIC_KEYS:
            del fields[key]
            redacted = True
    return redacted


def sanitize(event: TelemetryEvent) -> tuple[TelemetryEvent, bool]:
    """Return (sanitized_event, redacted) with raw biometrics removed off-device."""
    biometrics = deepcopy(event.biometrics)
    metadata = deepcopy(event.metadata)
    emg_allowed = _emg_allowed(event)
    redacted = _scrub_fields(biometrics, emg_allowed)
    redacted = _scrub_fields(metadata, emg_allowed) or redacted
    sanitized = event.model_copy(update={"biometrics": biometrics, "metadata": metadata})
    return sanitized, redacted
