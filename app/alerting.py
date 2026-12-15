from __future__ import annotations

import httpx

from app.models import TelemetryEvent


class AlertDispatcher:
    """Twilio/SMS failover dispatching with duplicate-call suppression."""

    def __init__(
        self,
        account_sid: str = "",
        auth_token: str = "",
        from_number: str = "",
        to_number: str = "",
    ) -> None:
        self.account_sid = account_sid
        self.auth_token = auth_token
        self.from_number = from_number
        self.to_number = to_number
        self._dialed: set[str] = set()

    def _enabled(self) -> bool:
        return bool(
            self.account_sid and self.auth_token and self.from_number and self.to_number
        )

    async def dispatch(self, event: TelemetryEvent, *, suppress_duplicate: bool = True) -> bool:
        if event.offline_dispatched:
            return False
        if suppress_duplicate and event.event_id in self._dialed:
            return False
        self._dialed.add(event.event_id)
        return await self._place_call(event)

    async def _place_call(self, event: TelemetryEvent) -> bool:
        if not self._enabled():
            return False
        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Calls.json"
        )
        data = {
            "To": self.to_number,
            "From": self.from_number,
            "Url": f"https://example.invalid/twiml/{event.event_id}",
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, data=data, auth=(self.account_sid, self.auth_token))
            return response.status_code in (200, 201)
