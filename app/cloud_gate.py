from __future__ import annotations

from app.alerting import AlertDispatcher
from app.audit import WormAuditLog
from app.models import CloudReceipt, TelemetryEvent
from app.policy import GatePolicy


class CloudSafetyGate:
    """Cloud Safety Gate: re-verifies dual-gate policy, WORM-audits, suppresses duplicate dials."""

    def __init__(
        self, policy: GatePolicy, audit: WormAuditLog, dispatcher: AlertDispatcher
    ) -> None:
        self.policy = policy
        self.audit = audit
        self.dispatcher = dispatcher

    async def on_sync(self, event: TelemetryEvent) -> CloudReceipt:
        self.policy.enforce()
        self.audit.append(
            {
                "event_id": event.event_id,
                "severity": event.severity.value,
                "offline_dispatched": event.offline_dispatched,
                "policy_hash": self.policy.computed_hash,
            }
        )
        dialed = await self.dispatcher.dispatch(event)
        return CloudReceipt(
            event_id=event.event_id,
            audited=True,
            dialed=dialed,
            duplicate_suppressed=bool(event.offline_dispatched) and not dialed,
            policy_hash=self.policy.computed_hash,
        )
