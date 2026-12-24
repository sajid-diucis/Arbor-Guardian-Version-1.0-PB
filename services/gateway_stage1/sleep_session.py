from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

DEFAULT_NIGHT_START_HOUR = 21
DEFAULT_NIGHT_END_HOUR = 7
DEFAULT_SESSION_MIN_BED_MIN = 20.0


def is_night(
    hour: int, start: int = DEFAULT_NIGHT_START_HOUR, end: int = DEFAULT_NIGHT_END_HOUR
) -> bool:
    return hour >= start or hour < end


@dataclass
class SleepSession:
    state: str = "AWAKE"
    bed_since: datetime | None = None
    bed_exit_at: datetime | None = None
    event_id: str = ""
    p2_check_answered: bool = False


class SleepSessionTracker:
    """Gateway-side absence timer and sleep-session state machine.

    A session starts after continuous bed presence for `session_min_bed_min`
    inside the configured night window. Bed exit during a session creates one
    episode and `event_id`; the same episode is used for P2_CHECK -> P1 so the
    outbox can deduplicate by event_id.
    """

    def __init__(
        self,
        *,
        night_start_hour: int = DEFAULT_NIGHT_START_HOUR,
        night_end_hour: int = DEFAULT_NIGHT_END_HOUR,
        session_min_bed_min: float = DEFAULT_SESSION_MIN_BED_MIN,
        now_fn: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.night_start_hour = night_start_hour
        self.night_end_hour = night_end_hour
        self.session_min_bed_min = session_min_bed_min
        self.now_fn = now_fn
        self._sessions: dict[str, SleepSession] = {}

    def _is_night(self, now: datetime) -> bool:
        return is_night(now.hour, self.night_start_hour, self.night_end_hour)

    def observe(self, key: str, bed_present: bool, now: datetime | None = None) -> SleepSession:
        now = now or self.now_fn()
        session = self._sessions.setdefault(key, SleepSession())
        night = self._is_night(now)

        if bed_present:
            if not night:
                if session.state in {"IN_SESSION", "ABSENT"}:
                    session.state = "AWAKE"
                    session.bed_exit_at = None
                    session.event_id = ""
                    session.p2_check_answered = False
                return session
            if session.state == "AWAKE":
                session.state = "IN_BED"
                session.bed_since = now
                return session
            if session.state == "IN_BED":
                if session.bed_since is not None and (
                    now - session.bed_since
                ).total_seconds() >= self.session_min_bed_min * 60.0:
                    session.state = "IN_SESSION"
                return session
            if session.state == "ABSENT":
                if session.bed_exit_at is not None:
                    session.state = "IN_SESSION"
                    session.bed_exit_at = None
                    session.event_id = ""
                    session.p2_check_answered = False
                else:
                    session.state = "IN_SESSION"
                return session
            return session

        if not bed_present:
            if session.state == "IN_BED":
                session.state = "AWAKE"
                session.bed_since = None
                return session
            if session.state == "IN_SESSION":
                session.state = "ABSENT"
                session.bed_exit_at = now
                session.event_id = uuid.uuid4().hex
                session.p2_check_answered = False
                return session
            if session.state == "ABSENT":
                return session
            return session

        return session

    def dt_minutes(self, key: str, now: datetime | None = None) -> float:
        now = now or self.now_fn()
        session = self._sessions.get(key)
        if session is None or session.state != "ABSENT" or session.bed_exit_at is None:
            return 0.0
        return max(0.0, (now - session.bed_exit_at).total_seconds() / 60.0)

    def current(self, key: str) -> SleepSession:
        return self._sessions.setdefault(key, SleepSession())

    def set_p2_check_answered(self, key: str) -> None:
        self._sessions.setdefault(key, SleepSession()).p2_check_answered = True

    def close_episode(self, key: str) -> float | None:
        """Return the absence duration in minutes when a person returns to bed."""
        session = self._sessions.get(key)
        if session is None or session.state != "ABSENT":
            return None
        if session.bed_exit_at is None:
            return None
        minutes = (self.now_fn() - session.bed_exit_at).total_seconds() / 60.0
        session.state = "IN_SESSION"
        session.bed_exit_at = None
        session.event_id = ""
        session.p2_check_answered = False
        return max(0.0, minutes)

    def reset(self, key: str) -> None:
        self._sessions.pop(key, None)
