from __future__ import annotations

import random
from dataclasses import dataclass

SCOPE_P4 = "P4"
ALLOWED_LOCALES = ("bn", "en")
ALLOWED_UX_TONES = ("calm", "concise", "detailed")
ALLOWED_ACTION_CATEGORIES = frozenset({"digest_time", "locale", "ux_tone"})
_DIGEST_SLOTS_LOCAL = ("08:00", "09:00", "10:00", "20:00", "21:00")


class BanditScopeError(RuntimeError):
    """Raised when the P4-only bandit is asked to touch P1/P2 dispatch or thresholds."""


@dataclass(frozen=True)
class BanditContext:
    patient_id: str
    locale_hint: str = "bn"
    hour_of_day: int = 10
    severity_scope: str = SCOPE_P4


@dataclass(frozen=True)
class BanditAction:
    category: str
    value: str


@dataclass(frozen=True)
class BanditDecision:
    patient_id: str
    locale: str
    digest_slot_local: str
    ux_tone: str
    severity_scope: str = SCOPE_P4
    action_categories: tuple[str, ...] = ("digest_time", "locale", "ux_tone")


class ContextualBanditP4:
    """Deterministic epsilon-greedy policy bound to digest timing/language/UX only.

    The bandit has no fields or methods that can mutate P1/P2 thresholds, precedence,
    or cloud dispatch. Passing a non-P4 severity_scope fails closed.
    """

    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random(0)  # noqa: S311 - bandit exploration, not crypto
        self._arm_scores: dict[str, float] = {
            "digest_time_08": 0.0,
            "digest_time_09": 0.0,
            "digest_time_10": 0.0,
            "digest_time_20": 0.0,
            "digest_time_21": 0.0,
            "locale_bn": 0.0,
            "locale_en": 0.0,
            "ux_calm": 0.0,
            "ux_concise": 0.0,
            "ux_detailed": 0.0,
        }

    def _require_p4(self, context: BanditContext) -> None:
        if context.severity_scope != SCOPE_P4 or context.severity_scope in ("P1", "P2"):
            raise BanditScopeError(
                f"contextual bandit is P4-only; got severity_scope={context.severity_scope}"
            )

    def _validate_action(self, category: str, value: str) -> BanditAction:
        if category not in ALLOWED_ACTION_CATEGORIES:
            raise BanditScopeError(f"action category not allowed: {category}")
        if category == "locale" and value not in ALLOWED_LOCALES:
            raise BanditScopeError(f"locale not allowed: {value}")
        if category == "ux_tone" and value not in ALLOWED_UX_TONES:
            raise BanditScopeError(f"ux_tone not allowed: {value}")
        if category == "digest_time" and value not in _DIGEST_SLOTS_LOCAL:
            raise BanditScopeError(f"digest time not allowed: {value}")
        return BanditAction(category=category, value=value)

    def select(self, context: BanditContext) -> BanditDecision:
        self._require_p4(context)
        locale = context.locale_hint if context.locale_hint in ALLOWED_LOCALES else "bn"
        if locale == "en":
            digest_slot = self._greedy_slot(
                "digest_time_", ("08:00", "09:00", "10:00", "20:00", "21:00")
            )
        elif context.hour_of_day >= 6 and context.hour_of_day < 12:
            digest_slot = self._greedy_slot("digest_time_", ("08:00", "09:00", "10:00"))
        else:
            digest_slot = self._greedy_slot("digest_time_", ("20:00", "21:00"))
        ux_tone = self._greedy_tone()
        if self.rng.random() < 0.1:
            ux_tone = self.rng.choice(ALLOWED_UX_TONES)
        return BanditDecision(
            patient_id=context.patient_id,
            locale=locale,
            digest_slot_local=digest_slot,
            ux_tone=ux_tone,
        )

    def _greedy_slot(self, prefix: str, slots: tuple[str, ...]) -> str:
        best_slot = slots[0]
        best_score = float("-inf")
        for slot in slots:
            score = self._arm_scores[f"{prefix}{slot.split(':')[0]}"]
            if score > best_score:
                best_score = score
                best_slot = slot
        return best_slot

    def _greedy_tone(self) -> str:
        best_tone = "calm"
        best_score = float("-inf")
        for tone in ALLOWED_UX_TONES:
            score = self._arm_scores[f"ux_{tone}"]
            if score > best_score:
                best_score = score
                best_tone = tone
        return best_tone

    def update(self, context: BanditContext, action: BanditAction, reward: float) -> None:
        self._require_p4(context)
        self._validate_action(action.category, action.value)
        reward = min(1.0, max(-1.0, float(reward)))
        if action.category == "digest_time":
            key = f"digest_time_{action.value.split(':')[0]}"
        elif action.category == "ux_tone":
            key = f"ux_{action.value}"
        else:
            key = f"{action.category}_{action.value}"
        if key not in self._arm_scores:
            raise BanditScopeError(f"bandit arm is not tracked: {key}")
        self._arm_scores[key] += 0.05 * (reward - self._arm_scores[key])
