from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ACTION_SEND_APPROVED_UPDATE = "SEND_APPROVED_UPDATE"
ACTION_CONTACT_NEXT_APPROVED = "CONTACT_NEXT_APPROVED"
ACTION_SHARE_CHECKED_ACCOUNT = "SHARE_CHECKED_ACCOUNT"
ACTION_WAIT = "WAIT"
ACTION_CLOSE = "CLOSE"

ALLOWED_ACTIONS = frozenset(
    {
        ACTION_SEND_APPROVED_UPDATE,
        ACTION_CONTACT_NEXT_APPROVED,
        ACTION_SHARE_CHECKED_ACCOUNT,
        ACTION_WAIT,
        ACTION_CLOSE,
    }
)

ARTICLE_50_LABEL = (
    "Automated, non-diagnostic safety coordination per EU AI Act Article 50. "
    "This is not medical advice."
)

DIAGNOSTIC_TERMS = (
    "diagnosis",
    "diagnose",
    "disease",
    "medication",
    "dosage",
    "prescription",
    "myocardial",
    "diabetes",
    "hypertension",
    "drug",
    "mg",
    "mcg",
    "treat",
    "cure",
)

DIAGNOSTIC_BN_TERMS = (
    "রোগ নির্ণয়",
    "ঔষধ",
    "ডোজ",
    "চিকিৎসা",
    "প্রেসক্রিপশন",
)

APPROVED_UPDATES: dict[str, dict[str, str]] = {
    "ack_received": {
        "text_en": "Thank you, your reply was received. The alert already went out; "
        "the care team is coordinating. No medical assessment is provided.",
        "text_bn": "ধন্যবাদ, আপনার উত্তর পাওয়া গেছে। অ্যালার্ট আগেই পাঠানো হয়েছে; "
        "যত্ন দল সমন্বয় করছে। এটি শুধু তথ্য; ডাক্তারি পরামর্শ নয়।",
    },
    "contacting_next": {
        "text_en": "No confirmation yet, so the next approved contact is being called. "
        "The emergency alert is unchanged.",
        "text_bn": "এখনো নিশ্চিত করা যায়নি, তাই পরবর্তী অনুমোদিত ব্যক্তিকে কল করা হচ্ছে। "
        "জরুরি অ্যালার্ট অপরিবর্তিত।",
    },
    "still_waiting": {
        "text_en": "Still waiting for a reply. The alert stands; nothing is delayed or cancelled.",
        "text_bn": "এখনো উত্তরের অপেক্ষায়। অ্যালার্ট বহাল; কিছু বিলম্বিত বা বাতিল হয়নি।",
    },
}


def contains_medical_advice(text: str) -> bool:
    lowered = text.lower()
    if any(term in lowered for term in DIAGNOSTIC_TERMS):
        return True
    return any(term in text for term in DIAGNOSTIC_BN_TERMS)


@dataclass(frozen=True)
class RuleVerdict:
    allowed: bool
    reason: str


def check_action(action: str, detail: dict[str, Any]) -> RuleVerdict:
    """Fail closed: only the four coordination actions plus human close are allowed.

    The agent can never delay or cancel an alert (no such action exists) and can
    never send medical advice (approved templates + diagnostic lexicon guard).
    """
    if action not in ALLOWED_ACTIONS:
        return RuleVerdict(False, f"action {action!r} is not an allowed coordination action")
    if action == ACTION_SEND_APPROVED_UPDATE:
        update_id = str(detail.get("update_id", ""))
        if update_id not in APPROVED_UPDATES:
            return RuleVerdict(False, f"update {update_id!r} is not an approved template")
        text = str(detail.get("text_en", "")) + " " + str(detail.get("text_bn", ""))
        if contains_medical_advice(text):
            return RuleVerdict(False, "update text contains diagnostic or treatment language")
    if action == ACTION_CONTACT_NEXT_APPROVED:
        contact = detail.get("contact") or {}
        if not contact.get("approved", False):
            return RuleVerdict(False, "next contact is not on the approved roster")
        if not str(contact.get("number", "")):
            return RuleVerdict(False, "approved contact has no number")
    if action == ACTION_SHARE_CHECKED_ACCOUNT:
        text = str(detail.get("text", ""))
        if contains_medical_advice(text):
            return RuleVerdict(False, "account text contains diagnostic or treatment language")
        if ARTICLE_50_LABEL not in text:
            return RuleVerdict(False, "account text must carry the Article 50 disclosure")
    if action == ACTION_CLOSE and not str(detail.get("closed_by", "")).strip():
        return RuleVerdict(False, "only a named person can close the incident")
    return RuleVerdict(True, "ok")


def build_checked_account(
    event_id: str,
    severity: str,
    actions_taken: list[str],
    ack_status: str,
) -> str:
    facts = (
        f"Incident {event_id}: severity {severity}; alert dispatched by the safety gate. "
        f"Acknowledgement status: {ack_status or 'pending'}. "
        f"Coordination actions so far: {', '.join(actions_taken) or 'none'}."
    )
    return f"{facts} {ARTICLE_50_LABEL}"


def classify_reply(text: str) -> str:
    lowered = text.strip().lower()
    if lowered in {"1", "ok", "okay", "fine", "yes", "confirm", "received"}:
        return "ACK"
    if lowered in {"help", "999", "emergency", "sos"}:
        return "HELP"
    if lowered in {"status", "update", "account", "what happened"}:
        return "STATUS"
    if lowered in {"close", "closed", "resolved", "stand down"}:
        return "CLOSE"
    return "NONE"
