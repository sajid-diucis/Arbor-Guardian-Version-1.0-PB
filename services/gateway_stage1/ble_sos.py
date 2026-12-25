"""Gateway-side BLE SOS intake from the nRF52840 wristband.

The wristband notifies a 4-byte counter and repeats the same counter until the
gateway acknowledges it. Repeats are deduped per device; every frame is ACKed
so a lost ACK cannot leave the band repeating forever. A new counter is a new
SOS episode and is passed to Stage 1 as P1. P1 is never suppressed here: if
the policy path returns nothing, an explicit P1 alert is emitted (fail open).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

_SERVICES_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICES_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICES_ROOT))

from policy_engine import AlertDetail  # noqa: E402

if TYPE_CHECKING:
    from stage1_worker import Stage1Worker

TOPIC_BLE_SOS = "v1/+/+/ble/sos"


class BleSosFrame(BaseModel):
    """SOS notification bridged from the BLE central to the gateway."""

    device_id: str = Field(min_length=1)
    counter: int = Field(ge=0, le=2**32 - 1)


@dataclass(frozen=True)
class SosOutcome:
    ack: dict[str, object]
    alert: AlertDetail | None
    duplicate: bool
    device_id: str


class BleSosReceiver:
    def __init__(self, worker: Stage1Worker) -> None:
        self.worker = worker
        self._last_counter: dict[str, int] = {}

    def handle_sos(
        self, tenant: str, patient: str, device_id: str, counter: int
    ) -> SosOutcome:
        key = f"{tenant}/{patient}/{device_id}"
        ack: dict[str, object] = {"device_id": device_id, "counter": counter}
        if key in self._last_counter and self._last_counter[key] == counter:
            return SosOutcome(ack=ack, alert=None, duplicate=True, device_id=device_id)
        self._last_counter[key] = counter
        alert = self.worker.on_telemetry(
            tenant, patient, {"wristband_sos": True, "device_id": device_id}
        )
        if alert is None or alert.severity != "P1":
            alert = AlertDetail(
                "P1",
                "P1_ESCALATION",
                "wristband SOS over BLE",
                self.worker.policy_hash,
                voice=True,
                sms=True,
            )
        return SosOutcome(ack=ack, alert=alert, duplicate=False, device_id=device_id)
