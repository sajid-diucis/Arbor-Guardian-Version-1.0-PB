from __future__ import annotations

from dataclasses import dataclass

P2_VOICE_TIMEOUT_SECONDS = 90.0
PROMPT_BN = "মা, আপনি কি বাথরুমে যাচ্ছেন, নাকি পানি খেতে উঠছেন?"
PROMPT_EN = "Are you going to the bathroom, or getting up for water?"

HELP_INTENT = "HELP"
BATHROOM_INTENT = "BATHROOM"
WATER_INTENT = "WATER"
FINE_INTENT = "FINE"
NO_ANSWER_INTENT = "NONE"

_AWAITING = "AWAITING_USER_CONFIRMATION"
_RESOLVED = "P2_CHECK_RESOLVED"
_ESCALATED = "ESCALATE_P1"


@dataclass(frozen=True)
class VoicePrompt:
    session_id: str
    text_bn: str
    text_en: str
    deadline_s: float
    severity: str = "P2_CHECK"


@dataclass(frozen=True)
class BedsideVoiceDecision:
    session_id: str
    outcome: str
    severity: str
    elapsed_s: float


class P2CheckVoiceDialog:
    """Bounded two-way bedside confirmation with automatic P1 escalation.

    The dialog never blocks external P1 triggers; it only resolves a `P2_CHECK`
    into either a local safe-resolution or an escalation when unanswered.
    """

    def __init__(self, timeout_seconds: float = P2_VOICE_TIMEOUT_SECONDS) -> None:
        self.timeout_seconds = float(timeout_seconds)

    def start(self, session_id: str, started_at_s: float) -> VoicePrompt:
        return VoicePrompt(
            session_id=session_id,
            text_bn=PROMPT_BN,
            text_en=PROMPT_EN,
            deadline_s=started_at_s + self.timeout_seconds,
        )

    def evaluate(
        self, prompt: VoicePrompt, now_s: float, response_intent: str = NO_ANSWER_INTENT
    ) -> BedsideVoiceDecision:
        elapsed = max(0.0, float(now_s) - (prompt.deadline_s - self.timeout_seconds))
        if now_s >= prompt.deadline_s:
            return BedsideVoiceDecision(
                session_id=prompt.session_id,
                outcome=_ESCALATED,
                severity="P1",
                elapsed_s=elapsed,
            )
        if response_intent == HELP_INTENT:
            return BedsideVoiceDecision(
                session_id=prompt.session_id,
                outcome=_ESCALATED,
                severity="P1",
                elapsed_s=elapsed,
            )
        if response_intent in {BATHROOM_INTENT, WATER_INTENT, FINE_INTENT}:
            return BedsideVoiceDecision(
                session_id=prompt.session_id,
                outcome=_RESOLVED,
                severity="P2_CHECK",
                elapsed_s=elapsed,
            )
        return BedsideVoiceDecision(
            session_id=prompt.session_id,
            outcome=_AWAITING,
            severity="P2_CHECK",
            elapsed_s=elapsed,
        )
