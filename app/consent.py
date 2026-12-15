from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import ConsentRecord


class ConsentManager:
    """Bangladesh PDPA 2026 consent registry with live <=30s revocation."""

    def __init__(self, max_revocation_latency_s: int = 30) -> None:
        if max_revocation_latency_s > 30:
            raise ValueError("consent revocation must be live within at most 30s")
        self.max_revocation_latency_s = max_revocation_latency_s
        self._records: dict[str, ConsentRecord] = {}

    def grant(
        self, user_id: str, profiling_opt_out: bool, now: datetime | None = None
    ) -> ConsentRecord:
        record = ConsentRecord(
            user_id=user_id,
            profiling_opt_out=profiling_opt_out,
            granted_at=now or datetime.now(timezone.utc),
        )
        self._records[user_id] = record
        return record

    def revoke(self, user_id: str, now: datetime | None = None) -> ConsentRecord:
        record = self._records.get(user_id)
        if record is None:
            raise KeyError(user_id)
        record.revoked_at = now or datetime.now(timezone.utc)
        return record

    def is_revoked_at(self, user_id: str, now: datetime | None = None) -> bool:
        record = self._records.get(user_id)
        if record is None:
            return False
        current = now or datetime.now(timezone.utc)
        return record.revoked_at is not None and record.revoked_at <= current

    def is_live_within_bound(self, revoked_at: datetime, observed_at: datetime) -> bool:
        """Revocation must be observable no later than MAX_REVOCATION_LATENCY_S."""
        return observed_at - revoked_at <= timedelta(seconds=self.max_revocation_latency_s)

    def get(self, user_id: str) -> ConsentRecord | None:
        return self._records.get(user_id)
