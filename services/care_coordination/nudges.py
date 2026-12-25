from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .scope import ensure_p4

NudgeKind = Literal["HYDRATION", "CHECK_IN", "MEDICATION_ADHERENCE", "APPOINTMENT_FOLLOWUP"]

_NUDGE_BN: dict[str, str] = {
    "HYDRATION": "আজ গরম বেশি; পানি পান করার কথা মনে করিয়ে দিন।",
    "CHECK_IN": "কুশল জিজ্ঞাসার জন্য একটি সংক্ষিপ্ত খোঁজ নেওয়ার সময় হতে পারে।",
    "MEDICATION_ADHERENCE": "নির্ধারিত ওষুধ সেবনের সময় হয়েছে কি না তা যাচাই করুন; ডোজ পরিবর্তন করবেন না।",
    "APPOINTMENT_FOLLOWUP": "আগে থেকে তৈরি অ্যাপয়েন্টমেন্টের তারিখ কাছাকাছি; পরিবারকে মনে করিয়ে দিন।",
}
_NUDGE_EN: dict[str, str] = {
    "HYDRATION": "The heat is elevated today; a hydration reminder may help.",
    "CHECK_IN": "A short wellness check-in may be timely.",
    "MEDICATION_ADHERENCE": (
        "Verify whether a scheduled medication time has passed; do not change doses."
    ),
    "APPOINTMENT_FOLLOWUP": "A draft appointment is approaching; remind the family to confirm.",
}


@dataclass(frozen=True)
class CareNudge:
    kind: NudgeKind
    text_bn: str
    text_en: str
    non_diagnostic_disclaimer: bool = True


def render_nudge(kind: NudgeKind, locale: str = "bn", *, severity: str = "P4") -> CareNudge:
    ensure_p4(severity)
    if kind not in _NUDGE_BN:
        raise ValueError(f"unsupported care nudge kind: {kind}")
    if locale not in ("bn", "en"):
        raise ValueError(f"unsupported nudge locale: {locale}")
    return CareNudge(
        kind=kind,
        text_bn=_NUDGE_BN[kind],
        text_en=_NUDGE_EN[kind],
        non_diagnostic_disclaimer=True,
    )
