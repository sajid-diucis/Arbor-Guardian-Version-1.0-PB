"""Fixed-rule danger-sign triage.

No disease naming, no model. Every screen/file that shows the list must carry
the disclaimer. A "yes" or "not sure" answer means call 999 now. Bengali
answers are accepted and normalised to the same three values.
"""
from __future__ import annotations

from dataclasses import dataclass

DISCLAIMER = "Not yet reviewed by a doctor."

_YES = {"yes", "y", "হ্যাঁ", "হ্যা", "আছে", "acche", "ase"}
_NO = {"no", "n", "না", "nah", "নাই", "nei"}
_NOT_SURE = {"not sure", "unsure", "maybe", "জানি না", "জানিনা", "নিশ্চিত নই", "নিশ্চিত না", "nischit no"}

CALL_999 = "Phone 999 now"
OFFER_CLINIC = "Offer a clinic visit"


def normalize_answer(raw: object) -> str:
    """Public yes/no/not-sure normaliser; anything unclear becomes "not sure"."""
    return _normalize(raw)


@dataclass(frozen=True)
class DangerSign:
    key: str
    label_en: str
    label_bn: str


DANGER_SIGNS: tuple[DangerSign, ...] = (
    DangerSign("chest_pain", "Chest pain", "বুকে ব্যথা"),
    DangerSign("trouble_breathing", "Trouble breathing", "শ্বাস নিতে কষ্ট"),
    DangerSign(
        "sudden_weakness_or_slurred_speech",
        "Sudden weakness on one side or slurred speech",
        "হঠাৎ এক পাশ দুর্বল বা কথা জড়িয়ে যাওয়া",
    ),
    DangerSign("heavy_bleeding", "Heavy bleeding", "প্রচুর রক্তক্ষরণ"),
    DangerSign(
        "head_injury_after_fall",
        "Head injury after a fall",
        "পড়ে গিয়ে মাথায় আঘাত",
    ),
    DangerSign("cannot_be_woken", "The person cannot be woken", "রোগীকে জাগানো যাচ্ছে না"),
)


def _normalize(raw: object) -> str:
    value = str(raw or "").strip().lower()
    if value in _YES:
        return "yes"
    if value in _NO:
        return "no"
    if value in _NOT_SURE:
        return "not sure"
    return "not sure"


def evaluate_danger_signs(answers: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Return (result, normalised answers). Missing or unclear is "not sure"."""
    normalised: dict[str, str] = {
        sign.key: _normalize(answers.get(sign.key)) for sign in DANGER_SIGNS
    }
    result = CALL_999 if any(normalised[key] != "no" for key in normalised) else OFFER_CLINIC
    return result, normalised
