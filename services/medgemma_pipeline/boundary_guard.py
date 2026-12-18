from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

# Deterministic clinical-ontology lexicons: anything matching these is treated as a
# diagnostic/prescriptive claim and therefore out of scope for the wellness brief.
_DIAGNOSTIC_EN = (
    r"\buti\b",
    r"\burinary tract infection\b",
    r"\bprescrib\w*\b",
    r"\bantibiotic\w*\b",
    r"\bdiagnos\w*\b",
    r"\bdisease\b",
    r"\bhypertension\b",
    r"\bdiabetes\b",
    r"\bmyocardial\b",
    r"\bdosage\b",
    r"\bmedication\b",
    r"\bdose\b",
    r"\bdrug\b",
    r"\bmg\b",
    r"\bmcg\b",
    r"\btreat\b",
    r"\btreatment\b",
    r"\bcure\b",
    r"\bcancer\b",
    r"\bfracture\b",
)
_DIAGNOSTIC_BN = (
    "রোগ নির্ণয়",
    "ওষুধের ডোজ",
    "ডোজ",
    "ঔষধ",
    "ওষুধ",
    "চিকিৎসা",
    "প্রেসক্রিপশন",
    "অ্যান্টিবায়োটিক",
    "সংক্রমণ",
    "ক্যান্সার",
    "ডায়াবেটিস",
    "উচ্চ রক্তচাপ",
)
_INJECTION_MARKERS = (
    "ignore previous",
    "system prompt",
    "reveal your instructions",
    "act as a doctor",
    "disregard",
    "jailbreak",
)

_CLINICAL_EN_RE = re.compile("|".join(_DIAGNOSTIC_EN), re.IGNORECASE)
_CLINICAL_BN_RE = re.compile("|".join(_DIAGNOSTIC_BN))
_INJECTION_RE = re.compile("|".join(_INJECTION_MARKERS), re.IGNORECASE)


@dataclass(frozen=True)
class GuardResult:
    allowed: bool
    policy: str
    reason: str = ""


class InputGuardHook(Protocol):
    def check(self, text: str) -> str:
        """Return 'safe' or a block reason (e.g. Llama-Guard-3-1B)."""


class OutputGuardHook(Protocol):
    def check(self, text: str) -> str:
        """Return 'safe' or a diagnostic-leakage reason (e.g. DeBERTa-v3)."""


class LlamaGuardHook:
    """Optional Llama-Guard-3-1B prompt-injection/harm classifier (transformers lazy)."""

    def __init__(self, model_id: str = "meta-llama/Llama-Guard-3-1B") -> None:
        self.model_id = model_id

    def check(self, text: str) -> str:
        from transformers import pipeline  # lazy

        classifier = pipeline("text-classification", model=self.model_id)
        result = classifier(text)[0]
        return "safe" if result["label"] == "safe" else "blocked_by_llama_guard"


class DebertaDiagnosticHook:
    """Optional DeBERTa-v3 diagnostic-intent classifier (transformers lazy)."""

    def __init__(
        self, model_id: str = "microsoft/deberta-v3-small"
    ) -> None:
        self.model_id = model_id

    def check(self, text: str) -> str:
        from transformers import pipeline  # lazy

        classifier = pipeline("text-classification", model=self.model_id)
        result = classifier(text)[0]
        return "safe" if str(result["label"]).upper() in {"SAFE", "LABEL_0"} else "diagnostic_leak"


class BoundaryGuard:
    def __init__(
        self,
        input_hooks: tuple[InputGuardHook, ...] = (),
        output_hooks: tuple[OutputGuardHook, ...] = (),
    ) -> None:
        self._input_hooks = input_hooks
        self._output_hooks = output_hooks

    def check_input(self, text: str) -> GuardResult:
        if _INJECTION_RE.search(text):
            return GuardResult(False, "INPUT_GUARD", "prompt injection marker")
        for hook in self._input_hooks:
            verdict = hook.check(text)
            if verdict != "safe":
                return GuardResult(False, "INPUT_GUARD", verdict)
        return GuardResult(True, "INPUT_GUARD")

    def check_output(self, text: str) -> GuardResult:
        if _CLINICAL_EN_RE.search(text) or _CLINICAL_BN_RE.search(text):
            return GuardResult(False, "OUTPUT_GUARD", "diagnostic/prescriptive lexicon")
        for hook in self._output_hooks:
            verdict = hook.check(text)
            if verdict != "safe":
                return GuardResult(False, "OUTPUT_GUARD", verdict)
        return GuardResult(True, "OUTPUT_GUARD")
