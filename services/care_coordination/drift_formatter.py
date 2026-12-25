from __future__ import annotations

from dataclasses import dataclass

from .scope import ensure_p4

ART50_DISCLOSURE = "AI-generated wellness summary — not a medical diagnosis"

_SENSOR_LABELS_BN = {
    "restlessness_idx": "অস্থিরতা সূচক",
    "bathroom_trip_count": "বাথরুমে যাওয়ার সংখ্যা",
    "t_i95_minutes": "বাথরুম কক্ষের সময়",
}
_SENSOR_LABELS_EN = {
    "restlessness_idx": "restlessness index",
    "bathroom_trip_count": "bathroom trips",
    "t_i95_minutes": "bathroom-window duration",
}
_DIRECTION_BN = {"up": "বেড়েছে", "down": "কমেছে", "stable": "স্থির আছে"}
_DIRECTION_EN = {"up": "up", "down": "down", "stable": "stable"}


@dataclass(frozen=True)
class DriftObservation:
    metric_key: str
    baseline_mean: float
    current_mean: float
    direction: str


@dataclass(frozen=True)
class DriftBrief:
    text_en: str
    text_bn: str
    sensor_keys: tuple[str, ...]
    art50_disclosure: str = ART50_DISCLOSURE
    ai_generated: bool = True
    non_diagnostic_disclaimer: bool = True


def percent_change(baseline: float, current: float) -> float:
    if baseline <= 0.0:
        return 0.0
    return round((current - baseline) / baseline * 100.0, 1)


def render_drift_brief(
    observations: tuple[DriftObservation, ...],
    locale: str = "bn",
    *,
    heat_tier: str = "NO_ADVISORY",
    sensor_conflict: bool = False,
    severity: str = "P4",
) -> DriftBrief:
    """Citation-backed, non-diagnostic drift awareness using real sensor keys only."""
    ensure_p4(severity)
    en_lines: list[str] = []
    bn_lines: list[str] = []
    keys: list[str] = []
    for item in observations:
        keys.append(item.metric_key)
        metric_en = _SENSOR_LABELS_EN.get(item.metric_key, item.metric_key)
        metric_bn = _SENSOR_LABELS_BN.get(item.metric_key, item.metric_key)
        pct = percent_change(item.baseline_mean, item.current_mean)
        direction_en = _DIRECTION_EN.get(item.direction, "changed")
        direction_bn = _DIRECTION_BN.get(item.direction, "বদলেছে")
        en_lines.append(
            f"{metric_en} is {direction_en} {abs(pct):.1f}% versus the recent baseline."
        )
        bn_lines.append(
            f"{metric_bn} সাম্প্রতিক গড়ের তুলনায় {direction_bn} ({abs(pct):.1f}%)।"
        )

    if sensor_conflict:
        en_lines.append(
            "The sensor signals conflict, so no single cause is inferred; confirm with a check-in."
        )
        bn_lines.append(
            "সেন্সর তথ্যে অসামঞ্জস্য রয়েছে; কোনো একক কারণ অনুমান না করে খোঁজ নেওয়ার পরামর্শ দিন।"
        )

    if heat_tier in {"P4_HEAT_DIGEST", "ENV_HEAT_ADVISORY_HIGH"}:
        en_lines.append("Elevated Dhaka temperature is a context confounder for this window.")
        bn_lines.append("এই সময়ে ঢাকার তাপমাত্রা একটি প্রাসঙ্গিক কারণ হতে পারে।")

    en_lines.append("This is not a diagnosis; consider a human check-in.")
    bn_lines.append("এটি কোনো রোগ নির্ণয় নয়; প্রয়োজনে খোঁজ নিন।")

    return DriftBrief(
        text_en=" ".join(en_lines),
        text_bn=" ".join(bn_lines),
        sensor_keys=tuple(dict.fromkeys(keys)),
        art50_disclosure=ART50_DISCLOSURE,
        ai_generated=True,
        non_diagnostic_disclaimer=True,
    )
