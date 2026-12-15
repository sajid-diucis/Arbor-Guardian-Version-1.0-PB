from __future__ import annotations

import httpx

from app.biometric_guard import sanitize
from app.models import CRITICAL_SEVERITIES, SafetyDecision, TelemetryEvent
from app.policy import GatePolicy


class LocalSafetyGate:
    """Local Safety Gate: zero-LLM classification plus gateway-side WAN failover."""

    def __init__(self, policy: GatePolicy, wan_timeout_s: float = 2.0) -> None:
        self.policy = policy
        self.wan_timeout_s = wan_timeout_s

    def classify(self, event: TelemetryEvent, *, rate_limited: bool = False) -> SafetyDecision:
        self.policy.enforce()
        clean, redacted = sanitize(event)
        if clean.severity in CRITICAL_SEVERITIES:
            allowed = True
            reason = "critical P1/P2: never rate-limited, privacy-suspended, or opt-out blocked"
        else:
            if rate_limited:
                allowed = False
                reason = "P3/P4 rate-limited"
            elif clean.privacy_paused:
                allowed = False
                reason = "privacy_paused suppresses non-critical wellness processing"
            elif clean.profiling_opt_out:
                allowed = False
                reason = "PROFILING_OPT_OUT blocks non-critical wellness processing"
            else:
                allowed = True
                reason = "non-critical wellness processing allowed"
        return SafetyDecision(
            event_id=clean.event_id,
            severity=clean.severity,
            allowed=allowed,
            reason=reason,
            biometrics_redacted=redacted,
            policy_hash=self.policy.computed_hash,
        )

    async def dispatch_to_cloud(
        self, event: TelemetryEvent, cloud_sync_url: str, decision: SafetyDecision | None = None
    ) -> SafetyDecision:
        decision = decision or self.classify(event)
        if not decision.allowed:
            return decision
        try:
            async with httpx.AsyncClient(timeout=self.wan_timeout_s) as client:
                response = await client.post(
                    cloud_sync_url, json=event.model_dump(mode="json")
                )
                response.raise_for_status()
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError):
            decision.offline_dispatched = True
            decision.reason = "WAN timeout exceeded (>2.0s); offline failover dispatched locally"
        return decision
