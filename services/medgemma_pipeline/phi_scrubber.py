from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

PHONE_MASK = "[REDACTED_PHONE]"
NID_MASK = "[REDACTED_NID]"
EMAIL_MASK = "[REDACTED_EMAIL]"
ADDRESS_MASK = "[REDACTED_ADDRESS]"

_PHONE_RE = re.compile(r"(?<!\d)(?:\+?880|0)1[3-9]\d{8}(?!\d)")
_NID_17_RE = re.compile(r"(?<!\d)\d{17}(?!\d)")
_NID_10_RE = re.compile(r"(?<!\d)\d{10}(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_ADDRESS_RE = re.compile(
    r"\b(?:house|road|block|lane|flat|village|thana|district|dhaka|chittagong|"
    r"বাসা|রোড|ব্লক|লেন|গ্রাম|থানা|জেলা|ঢাকা|চট্টগ্রাম|মিরপুর|গুলশান|ধানমন্ডি)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ScrubResult:
    text: str
    findings: tuple[str, ...] = field(default_factory=tuple)


class NerHook(Protocol):
    def scrub(self, text: str) -> str:
        """Optional neural PHI scrubber (Presidio/XLM-RoBERTa)."""


class PresidioHook:
    """Microsoft Presidio analyzer hook; imported lazily so CI runs offline."""

    def __init__(self, entities: tuple[str, ...] = ("PHONE_NUMBER", "EMAIL_ADDRESS", "ID")) -> None:
        self.entities = entities

    def scrub(self, text: str) -> str:
        from presidio_analyzer import AnalyzerEngine  # lazy
        from presidio_anonymizer import AnonymizerEngine

        analyzer = AnalyzerEngine()
        anonymizer = AnonymizerEngine()
        results = analyzer.analyze(text=text, language="en", entities=list(self.entities))
        return anonymizer.anonymize(text=text, analyzer_results=results).text


class XlmRobertaNerHook:
    """Optional Bangla NER hook; transformers must be installed for live use."""

    def scrub(self, text: str) -> str:
        from transformers import pipeline  # lazy

        ner = pipeline("ner", model="xlm-roberta-large", aggregation_strategy="simple")
        for entity in ner(text):
            if entity.get("entity_group") in {"LOC", "PER", "ORG"}:
                text = text.replace(entity["word"], "[REDACTED_ENTITY]")
        return text


class BanglaEnglishPhiScrubber:
    """Deterministic, offline-first PHI scrubber for pre-LLM prompt building."""

    def __init__(self, hooks: tuple[NerHook, ...] = ()) -> None:
        self._hooks = hooks

    def _regex_scrub(self, text: str) -> tuple[str, list[str]]:
        findings: list[str] = []
        for pattern, label, token in (
            (_PHONE_RE, "BD_PHONE", PHONE_MASK),
            (_NID_17_RE, "NID_17", NID_MASK),
            (_NID_10_RE, "NID_10", NID_MASK),
            (_EMAIL_RE, "EMAIL", EMAIL_MASK),
        ):
            if pattern.search(text):
                findings.append(label)
                text = pattern.sub(token, text)
        if _ADDRESS_RE.search(text):
            findings.append("ADDRESS_HINT")
        return text, findings

    def scrub(self, text: str) -> ScrubResult:
        text, findings = self._regex_scrub(text)
        for hook in self._hooks:
            text = hook.scrub(text)
        return ScrubResult(text=text, findings=tuple(dict.fromkeys(findings)))

    def detect_phi(self, text: str) -> tuple[str, ...]:
        return self.scrub(text).findings
