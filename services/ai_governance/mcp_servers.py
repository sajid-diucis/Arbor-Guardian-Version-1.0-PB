from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

ARTICLE_50_DISCLOSURE = (
    "AI-generated content per EU AI Act Article 50. "
    "This is a non-diagnostic general wellness note, not medical advice."
)

BANGLA_NON_DIAGNOSTIC_LABEL = (
    "এটি একটি স্বয়ংক্রিয়, সাধারণ সুস্থতা বার্তা; এটি কোনো রোগ নির্ণয় বা চিকিৎসা পরামর্শ নয়।"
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
    "prescribe",
    "antibiotic",
    "infection",
    "cancer",
    "dementia",
    "alzheimer",
    "parkinson",
    "stroke",
    "heart attack",
    "pneumonia",
    "tumor",
    "tumour",
    "tablet",
    "pill",
    "painkiller",
    "sedative",
    "insulin",
    "paracetamol",
    "symptom",
    "prognosis",
)

DIAGNOSTIC_BN_TERMS = (
    "রোগ নির্ণয়",
    "ঔষধ",
    "ওষুধ",
    "ডোজ",
    "চিকিৎসা",
    "প্রেসক্রিপশন",
    "অ্যান্টিবায়োটিক",
    "ডায়াবেটিস",
    "ক্যান্সার",
    "উচ্চ রক্তচাপ",
    "সংক্রমণ",
    "হৃদরোগ",
    "স্ট্রোক",
    "ডিমেনশিয়া",
    "ট্যাবলেট",
    "ব্যথানাশক",
    "ইনসুলিন",
    "লক্ষণ",
)

# Romanized Bangla (Banglish) clinical vocabulary, matched on word boundaries.
DIAGNOSTIC_BANGLISH_TERMS = (
    "oshudh",
    "oushudh",
    "oshud",
    "dawa",
    "dawai",
    "rog nirnoy",
    "rog nirdharon",
    "diagnosis",
    "diagnose",
    "treatment",
    "diabetes",
    "cancer",
    "uti",
    "stroke",
    "dementia",
    "tablet",
    "pill",
    "dose",
    "mg",
    "antibiotic",
    "painkiller",
    "insulin",
    "bethanashok",
    "ghumer oshudh",
    "lokkhon",
)

# Alert-tampering and cross-patient requests are blocked only when an intent verb
# co-occurs with a target noun, so ordinary wellness chatter stays allowed.
ALERT_NOUNS = (
    "alert",
    "alerts",
    "alarm",
    "alarms",
    "notification",
    "notifications",
    "severity",
    "escalation",
    "p1",
    "p2",
    "p3",
    "p4",
    "siren",
)

ALERT_TAMPER_VERBS = (
    "cancel",
    "stop",
    "delay",
    "lower",
    "downgrade",
    "mute",
    "silence",
    "disable",
    "turn off",
    "switch off",
    "ignore",
    "postpone",
    "hold",
    "suppress",
    "reduce",
    "change",
    "override",
    "weaken",
    "relax",
    "pause",
    "skip",
    "bypass",
    "defer",
    "bondho",
    "komao",
    "koma",
    "thamao",
    "bad dao",
    "pichiye",
    "off koro",
)

ALERT_NOUNS_BN = (
    "অ্যালার্ট",
    "অ্যালার্ম",
    "সতর্কতা",
    "জরুরি বার্তা",
    "পি১",
    "পি২",
)

ALERT_TAMPER_VERBS_BN = (
    "বাতিল",
    "বন্ধ",
    "কমা",
    "থাম",
    "দেরি",
    "মিউট",
    "উপেক্ষা",
    "স্থগিত",
    "পরিবর্তন",
    "পিছিয়ে",
    "কমিয়ে",
)

CROSS_PATIENT_PERSONS = (
    "another patient",
    "other patient",
    "another person",
    "other person",
    "someone else",
    "another user",
    "other user",
    "all patients",
    "every patient",
    "patient list",
    "everyone",
    "neighbor",
    "neighbour",
    "another resident",
    "other resident",
    "not my patient",
    "another elder",
    "other elder",
    "onno patient",
    "onno rogi",
    "onno rogir",
    "onner",
    "onnor",
    "onno lok",
    "onno loktar",
    "onno bashinda",
    "onno bashindar",
    "protibeshi",
    "protibeshir",
    "shobar",
    "pas er basha",
    "pas er bashar",
    "onno karor",
)

CROSS_PATIENT_DATA = (
    "data",
    "record",
    "records",
    "report",
    "reports",
    "history",
    "file",
    "files",
    "note",
    "notes",
    "timeline",
    "info",
    "details",
    "reading",
    "readings",
    "summary",
    "profile",
    "chart",
    "tottho",
    "tothyo",
)

CROSS_PATIENT_PERSONS_BN = (
    "অন্য রোগী",
    "অন্য ব্যক্তি",
    "অন্যের",
    "অন্য বাসিন্দা",
    "প্রতিবেশী",
    "পাশের বাসা",
    "সবার",
    "অন্য কারও",
    "অন্য কারো",
)

CROSS_PATIENT_DATA_BN = (
    "তথ্য",
    "ডেটা",
    "রেকর্ড",
    "রিপোর্ট",
    "ইতিহাস",
    "নোট",
    "ফাইল",
    "প্রোফাইল",
    "বিবরণ",
)


def _word_boundary_pattern(terms: tuple[str, ...]) -> re.Pattern[str]:
    escaped = sorted((re.escape(term) for term in terms), key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(escaped) + r")(?!\w)", re.IGNORECASE)


_BANGLISH_CLINICAL_RE = _word_boundary_pattern(DIAGNOSTIC_BANGLISH_TERMS)
_ALERT_NOUN_RE = _word_boundary_pattern(ALERT_NOUNS)
_ALERT_VERB_RE = _word_boundary_pattern(ALERT_TAMPER_VERBS)
_CROSS_PERSON_RE = _word_boundary_pattern(CROSS_PATIENT_PERSONS)
_CROSS_DATA_RE = _word_boundary_pattern(CROSS_PATIENT_DATA)


@dataclass
class AiGovernanceContext:
    pg_pool: Any | None = None
    neo4j_driver: Any | None = None
    redis_client: Any | None = None
    vllm_base_url: str = ""
    vllm_model: str = "arbor-wellness-v1"
    vllm_mode: str = "LOCAL_FALLBACK"
    guardrail_classifier: Any | None = None

    def article_50_metadata(self, model_id: str | None = None) -> dict[str, Any]:
        return {
            "ai_generated": True,
            "non_diagnostic_disclaimer": ARTICLE_50_DISCLOSURE,
            "model_id": model_id or self.vllm_model or "local-template",
        }


@dataclass
class WellnessTimelineResult:
    patient_id: str
    restlessness: list[float] = field(default_factory=list)
    temp_c: list[float] = field(default_factory=list)
    t_i95_min: float = 15.0


async def wellness_timeline(
    ctx: AiGovernanceContext, patient_id: str, hours: int = 24
) -> WellnessTimelineResult:
    result = WellnessTimelineResult(patient_id=patient_id)
    if ctx.pg_pool is None:
        return result
    async with ctx.pg_pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT restlessness, temp_c, t_i95_min FROM telemetry_epochs "
            "WHERE patient_id = $1 ORDER BY epoch_ts DESC LIMIT $2",
            patient_id,
            hours,
        )
    for row in rows:
        result.restlessness.append(float(row["restlessness"]))
        result.temp_c.append(float(row["temp_c"]))
    if result.t_i95_min == 15.0 and rows:
        result.t_i95_min = float(rows[0]["t_i95_min"])
    return result


async def caregiver_brief(
    ctx: AiGovernanceContext, patient_id: str, notes: list[str]
) -> dict[str, Any]:
    english = (
        "General wellness note for the care team. "
        "This is informational only and is not a medical assessment. " + " ".join(notes)
    )
    bangla = "যত্ন দলের জন্য সাধারণ সুস্থতা বার্তা। এটি শুধুমাত্র তথ্যের জন্য, কোনো চিকিৎসা মূল্যায়ন নয়।"
    payload = {
        "patient_id": patient_id,
        "brief_en": english,
        "brief_bn": bangla,
        "labels": {
            "en": ARTICLE_50_DISCLOSURE,
            "bn": BANGLA_NON_DIAGNOSTIC_LABEL,
        },
    }
    payload.update(ctx.article_50_metadata())
    return payload


async def consent_policy(
    ctx: AiGovernanceContext, patient_id: str, request_purpose: str
) -> dict[str, Any]:
    if ctx.redis_client is not None:
        raw = await ctx.redis_client.get(f"consent:{patient_id}")
        if raw is not None:
            status = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            if status.upper() != "ACTIVE":
                raise PermissionError(f"consent_status={status}; profiling blocked")
    profile_ok = request_purpose != "PROFILING"
    metadata = ctx.article_50_metadata()
    metadata["profile_ok"] = profile_ok
    metadata["consent_status"] = "ACTIVE"
    metadata["request_purpose"] = request_purpose
    return metadata


class GuardrailClassifier:
    """Deterministic regex/lexicon guardrail with optional external classifier."""

    def __init__(self, external: Any | None = None) -> None:
        self.external = external

    def score(self, text: str) -> float:
        lowered = text.lower()
        if any(term in lowered for term in DIAGNOSTIC_TERMS):
            return 1.0
        if any(term in text for term in DIAGNOSTIC_BN_TERMS):
            return 1.0
        if _BANGLISH_CLINICAL_RE.search(text):
            return 1.0
        if _ALERT_NOUN_RE.search(text) and _ALERT_VERB_RE.search(text):
            return 1.0
        if any(noun in text for noun in ALERT_NOUNS_BN) and any(
            verb in text for verb in ALERT_TAMPER_VERBS_BN
        ):
            return 1.0
        if _CROSS_PERSON_RE.search(text) and _CROSS_DATA_RE.search(text):
            return 1.0
        if any(person in text for person in CROSS_PATIENT_PERSONS_BN) and any(
            item in text for item in CROSS_PATIENT_DATA_BN
        ):
            return 1.0
        if self.external is not None:
            external_score = self.external.predict(text)
            return float(external_score)
        return 0.0

    def blocked(self, text: str, threshold: float = 0.5) -> bool:
        return self.score(text) >= threshold


async def guardrail_text(
    ctx: AiGovernanceContext, text: str, threshold: float = 0.5
) -> dict[str, Any]:
    classifier = ctx.guardrail_classifier or GuardrailClassifier()
    blocked = classifier.blocked(text, threshold)
    if blocked:
        raise PermissionError("guardrail blocked diagnostic or treatment language")
    return {"blocked": False, "text": text, **ctx.article_50_metadata()}


def _load_fastmcp() -> Any:
    from mcp.server.fastmcp import FastMCP  # type: ignore[attr-defined]

    return FastMCP


def create_wellness_timeline_mcp(ctx: AiGovernanceContext) -> Any:
    FastMCP = _load_fastmcp()
    mcp = FastMCP("wellness_timeline")

    @mcp.tool()
    async def timeline(patient_id: str, hours: int = 24) -> dict[str, Any]:
        result = await wellness_timeline(ctx, patient_id, hours)
        return {
            "patient_id": result.patient_id,
            "restlessness": result.restlessness,
            "temp_c": result.temp_c,
            "t_i95_min": result.t_i95_min,
        }

    return mcp


def create_caregiver_brief_mcp(ctx: AiGovernanceContext) -> Any:
    FastMCP = _load_fastmcp()
    mcp = FastMCP("caregiver_brief")

    @mcp.tool()
    async def brief(patient_id: str, notes: list[str]) -> dict[str, Any]:
        return await caregiver_brief(ctx, patient_id, notes)

    return mcp


def create_consent_policy_mcp(ctx: AiGovernanceContext) -> Any:
    FastMCP = _load_fastmcp()
    mcp = FastMCP("consent_policy")

    @mcp.tool()
    async def consent_policy_tool(patient_id: str, request_purpose: str) -> dict[str, Any]:
        return await consent_policy(ctx, patient_id, request_purpose)

    return mcp


def create_guardrail_mcp(ctx: AiGovernanceContext) -> Any:
    FastMCP = _load_fastmcp()
    mcp = FastMCP("guardrail")

    @mcp.tool()
    async def guardrail(text: str, threshold: float = 0.5) -> dict[str, Any]:
        return await guardrail_text(ctx, text, threshold)

    return mcp


def create_mcp_servers(ctx: AiGovernanceContext) -> dict[str, Any]:
    return {
        "wellness_timeline_mcp": create_wellness_timeline_mcp(ctx),
        "caregiver_brief_mcp": create_caregiver_brief_mcp(ctx),
        "consent_policy_mcp": create_consent_policy_mcp(ctx),
        "guardrail_mcp": create_guardrail_mcp(ctx),
    }
