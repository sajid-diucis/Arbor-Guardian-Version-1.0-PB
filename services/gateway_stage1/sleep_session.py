from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

DEFAULT_NIGHT_START_HOUR = 21
DEFAULT_NIGHT_END_HOUR = 7
DEFAULT_SESSION_MIN_BED_MIN = 20.0
MORNING_WINDOW_MINUTES = 60.0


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
    last_bed_present: bool | None = None
    morning_departure: bool = False
    morning_notified: bool = False
    p2_recheck_at: datetime | None = None
    second_check_at: datetime | None = None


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
        morning_window_minutes: float = MORNING_WINDOW_MINUTES,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.night_start_hour = night_start_hour
        self.night_end_hour = night_end_hour
        self.session_min_bed_min = session_min_bed_min
        self.morning_window_minutes = morning_window_minutes
        self.now_fn = now_fn or (lambda: datetime.now().astimezone())
        self._sessions: dict[str, SleepSession] = {}

    def _is_night(self, now: datetime) -> bool:
        return is_night(now.hour, self.night_start_hour, self.night_end_hour)

    def known_bed_present(self, key: str) -> bool | None:
        session = self._sessions.get(key)
        return session.last_bed_present if session is not None else None

    def _minutes_until_night_end(self, now: datetime) -> float:
        if not self._is_night(now):
            return 0.0
        end_hour = self.night_end_hour
        end_time = now.replace(hour=end_hour, minute=0, second=0, microsecond=0)
        if end_time <= now:
            end_time += timedelta(days=1)
        return (end_time - now).total_seconds() / 60.0

    def observe(self, key: str, bed_present: bool, now: datetime | None = None) -> SleepSession:
        now = now or self.now_fn()
        session = self._sessions.setdefault(key, SleepSession())
        night = self._is_night(now)
        session.last_bed_present = bed_present

        if bed_present:
            if not night:
                if session.state in {"IN_SESSION", "ABSENT"}:
                    session.state = "AWAKE"
                    session.bed_exit_at = None
                    session.event_id = ""
                    session.p2_check_answered = False
                    session.morning_departure = False
                    session.morning_notified = False
                    session.p2_recheck_at = None
                    session.second_check_at = None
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
                    session.morning_departure = False
                    session.morning_notified = False
                    session.p2_recheck_at = None
                    session.second_check_at = None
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
                session.morning_departure = (
                    self._minutes_until_night_end(now) <= self.morning_window_minutes
                )
                session.morning_notified = False
                session.p2_recheck_at = None
                session.second_check_at = None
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
        session = self._sessions.setdefault(key, SleepSession())
        session.p2_check_answered = True
        session.morning_notified = True

    def plan_p2_recheck(self, key: str, at: datetime) -> None:
        session = self._sessions.setdefault(key, SleepSession())
        session.p2_check_answered = True
        session.morning_notified = True
        session.p2_recheck_at = at
        session.second_check_at = None

    def begin_p2_recheck(self, key: str, at: datetime) -> None:
        session = self._sessions.setdefault(key, SleepSession())
        session.p2_recheck_at = None
        session.second_check_at = at

    def clear_p2_recheck(self, key: str) -> None:
        session = self._sessions.setdefault(key, SleepSession())
        session.p2_recheck_at = None
        session.second_check_at = None

    def mark_morning_notified(self, key: str) -> None:
        self._sessions.setdefault(key, SleepSession()).morning_notified = True

    def close_episode(self, key: str, now: datetime | None = None) -> float | None:
        """Return the absence duration in minutes when a person returns to bed."""
        session = self._sessions.get(key)
        if session is None or session.state != "ABSENT":
            return None
        if session.bed_exit_at is None:
            return None
        now = now or self.now_fn()
        minutes = (now - session.bed_exit_at).total_seconds() / 60.0
        session.state = "IN_SESSION"
        session.bed_exit_at = None
        session.event_id = ""
        session.p2_check_answered = False
        session.morning_departure = False
        session.morning_notified = False
        session.p2_recheck_at = None
        session.second_check_at = None
        return max(0.0, minutes)

    def reset(self, key: str) -> None:
        self._sessions.pop(key, None)
