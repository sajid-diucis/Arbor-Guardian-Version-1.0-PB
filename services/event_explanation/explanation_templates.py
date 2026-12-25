"""Fixed bilingual templates, evidence labels and guardrail for event explanations."""

from __future__ import annotations

from typing import Any

EVIDENCE_OBSERVED = "Observed"
EVIDENCE_INFERRED = "Inferred"
EVIDENCE_UNKNOWN = "Unknown"
EVIDENCE_LABELS = frozenset({EVIDENCE_OBSERVED, EVIDENCE_INFERRED, EVIDENCE_UNKNOWN})

UNKNOWN_EN = "Unknown"
UNKNOWN_BN = "অজানা"

DISCLOSURE_EN = (
    "AI-generated account per EU AI Act Article 50. "
    "This is a non-diagnostic event summary, not medical advice."
)
DISCLOSURE_BN = (
    "এই বিবরণ স্বয়ংক্রিয়ভাবে তৈরি (EU AI Act অনুচ্ছেদ ৫০); "
    "এটি কোনো রোগ নির্ণয় বা চিকিৎসা পরামর্শ নয়।"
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
    "treat",
    "cure",
)
DIAGNOSTIC_BN_TERMS = ("রোগ নির্ণয়", "ঔষধ", "ডোজ", "চিকিৎসা", "প্রেসক্রিপশন")

KIND_TEXT = {
    "left_bed": ("Left the bed (bed sensor)", "বিছানা ছেড়েছেন (বেড সেন্সর)"),
    "P2_CHECK": ("Bedside voice check started", "বিছানার পাশে কণ্ঠে খোঁজ শুরু হয়েছে"),
    "answer": ("Person answered the voice check", "রোগী কণ্ঠ-খোঁজে সাড়া দিয়েছেন"),
    "alert": ("Emergency alert sent to the family", "পরিবারকে জরুরি সতর্কবার্তা পাঠানো হয়েছে"),
    "contact": ("Family contact was called", "পরিবারের যোগাযোগ নম্বরে কল করা হয়েছে"),
    "reply": ("Family replied by SMS", "পরিবার SMS-এ উত্তর দিয়েছেন"),
}


def has_diagnostic_language(text: str) -> bool:
    lowered = text.lower()
    if any(term in lowered for term in DIAGNOSTIC_TERMS):
        return True
    return any(term in text for term in DIAGNOSTIC_BN_TERMS)


def record_text(record: dict[str, Any]) -> tuple[str, str]:
    kind = str(record.get("kind", ""))
    if kind in KIND_TEXT:
        return KIND_TEXT[kind]
    source = str(record.get("source", "device"))
    return (f"{source} recorded {kind}", f"{source}: {kind} রেকর্ড করা হয়েছে")


def gap_text(start_iso: str, end_iso: str) -> tuple[str, str]:
    return (
        f"No records from {start_iso} to {end_iso}; what happened is {UNKNOWN_EN}.",
        f"{start_iso} থেকে {end_iso} পর্যন্ত কোনো রেকর্ড নেই; কী ঘটেছে তা {UNKNOWN_BN}।",
    )


def template_narrative(
    lines: list[dict[str, Any]], window_start: str, window_end: str
) -> dict[str, str]:
    observed = sum(1 for item in lines if item["evidence"] == EVIDENCE_OBSERVED)
    inferred = sum(1 for item in lines if item["evidence"] == EVIDENCE_INFERRED)
    unknown = sum(1 for item in lines if item["evidence"] == EVIDENCE_UNKNOWN)
    if lines:
        english = (
            f"Event account from {window_start} to {window_end}: "
            f"{observed} observed entries, {inferred} inferred entries and "
            f"{unknown} gaps marked {UNKNOWN_EN}. Every line cites a record ID."
        )
        bangla = (
            f"{window_start} থেকে {window_end} পর্যন্ত ঘটনার বিবরণ: "
            f"{observed}টি পর্যবেক্ষিত, {inferred}টি অনুমিত এবং "
            f"{unknown}টি ফাঁক {UNKNOWN_BN} হিসেবে চিহ্নিত। "
            "প্রতিটি লাইনে রেকর্ড আইডি রয়েছে।"
        )
    else:
        english = (
            f"No records were available from {window_start} to {window_end}; "
            f"the account is {UNKNOWN_EN}."
        )
        bangla = (
            f"{window_start} থেকে {window_end} পর্যন্ত কোনো রেকর্ড পাওয়া যায়নি; "
            f"বিবরণ {UNKNOWN_BN}।"
        )
    return {
        "narrative_en": f"{english} {DISCLOSURE_EN}",
        "narrative_bn": f"{bangla} {DISCLOSURE_BN}",
    }
