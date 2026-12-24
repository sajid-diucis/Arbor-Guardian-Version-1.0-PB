from __future__ import annotations

from typing import Any, Literal

ConsentStatus = Literal["ACTIVE", "PROFILING_OPT_OUT", "REVOKED", "UNKNOWN"]
ALLOWED_CONSENT_STATUSES = frozenset({"ACTIVE", "PROFILING_OPT_OUT", "REVOKED"})
PROFILING_BLOCKED = frozenset({"PROFILING_OPT_OUT", "REVOKED", "UNKNOWN"})


def normalize_status(raw: object) -> ConsentStatus:
    value = str(raw or "").strip().upper()
    if value == "GRANTED":
        return "ACTIVE"
    if value not in ALLOWED_CONSENT_STATUSES:
        return "UNKNOWN"
    return value  # type: ignore[return-value]


class ConsentStore:
    """PostgreSQL patient_consent is the source of truth; Redis is only a <=30s cache.

    Returns `UNKNOWN` when PostgreSQL and Redis disagree irreconcilably or are both
    unavailable, so profiling/AI fails closed instead of silently resuming as ACTIVE.
    """

    def __init__(
        self,
        redis_client: Any,
        postgres_pool: Any | None = None,
        ttl_s: int = 30,
    ) -> None:
        self.redis = redis_client
        self.postgres_pool = postgres_pool
        self.ttl_s = ttl_s

    async def _redis_get(self, key: str) -> str | None:
        if self.redis is None:
            return None
        raw = await self.redis.get(key)
        if raw is None:
            return None
        return raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)

    async def set(self, patient_id: str, status: str) -> None:
        status = normalize_status(status)
        if self.redis is not None:
            await self.redis.set(f"consent:{patient_id}", status, ex=self.ttl_s)
        if self.postgres_pool is not None:
            async with self.postgres_pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO patient_consent (patient_id, consent_status, updated_at)
                    VALUES ($1, $2, now())
                    ON CONFLICT (patient_id) DO UPDATE SET
                        consent_status = EXCLUDED.consent_status,
                        updated_at = EXCLUDED.updated_at
                    """,
                    patient_id,
                    status,
                )

    async def status(self, patient_id: str) -> ConsentStatus:
        cached = await self._redis_get(f"consent:{patient_id}")
        if cached is not None:
            cached_status = normalize_status(cached)
            if cached_status != "UNKNOWN":
                return cached_status

        if self.postgres_pool is not None:
            try:
                async with self.postgres_pool.acquire() as conn:
                    row = await conn.fetchrow(
                        "SELECT consent_status FROM patient_consent WHERE patient_id = $1",
                        patient_id,
                    )
                if row is not None:
                    status = normalize_status(row["consent_status"])
                    if self.redis is not None:
                        await self.redis.set(f"consent:{patient_id}", status, ex=self.ttl_s)
                    return status
            except Exception:
                if cached is not None:
                    return normalize_status(cached)
                return "UNKNOWN"
        return "UNKNOWN"

    async def profiling_allowed(self, patient_id: str) -> bool:
        return (await self.status(patient_id)) == "ACTIVE"

    async def profiling_blocked(self, patient_id: str) -> bool:
        return (await self.status(patient_id)) in PROFILING_BLOCKED
