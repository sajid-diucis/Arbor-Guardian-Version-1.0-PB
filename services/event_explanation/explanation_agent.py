"""LangGraph event explanation agent.

Runs only after the alert has been sent, so the P1/P2 critical path never
touches LangGraph or any model. Every published line cites a record ID.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
from common.model_usage import (
    AnswerCache,
    TokenUsageRecorder,
    run_cached_model_call,
)
from explanation_templates import (
    EVIDENCE_INFERRED,
    EVIDENCE_LABELS,
    EVIDENCE_OBSERVED,
    EVIDENCE_UNKNOWN,
    gap_text,
    has_diagnostic_language,
    record_text,
    template_narrative,
)

WINDOW_BEFORE_MIN = 60
WINDOW_AFTER_MIN = 30
GAP_MINUTES = 10
MEDGEMMA_TIMEOUT_S = 20.0
DEFAULT_MEDGEMMA_MODEL = "google/medgemma-4b-it"
EXPLANATION_PROMPT_VERSION = "explanation-narrative-v1"
TEMPLATE_MODEL_ID = "fixed-bilingual-template"


class ExplanationStore(Protocol):
    async def get_incident(self, incident_id: str) -> dict[str, Any] | None: ...

    async def alert_record_exists(self, event_id: str, patient_id: str) -> bool: ...

    async def fetch_records(
        self, patient_id: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]: ...

    async def insert_explanation(
        self,
        *,
        incident_id: str,
        patient_id: str,
        window_start: datetime,
        window_end: datetime,
        writer: str,
        model_id: str,
        template_fallback: bool,
        template_fallback_reason: str,
        narrative_en: str,
        narrative_bn: str,
        lines: list[dict[str, Any]],
        dropped_lines: list[dict[str, Any]],
        consent_status: str,
    ) -> dict[str, Any]: ...


class ConsentReader(Protocol):
    async def status(self, patient_id: str) -> str: ...


class AuditSink(Protocol):
    def append(self, entry: dict[str, Any]) -> str: ...


def parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value or "")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(UTC)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def order_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(records, key=lambda item: parse_ts(item.get("occurred_at")))


def _gap_line(start: datetime, end: datetime, anchor: dict[str, Any]) -> dict[str, Any]:
    english, bangla = gap_text(start.isoformat(), end.isoformat())
    return {
        "time": start.isoformat(),
        "text_en": english,
        "text_bn": bangla,
        "evidence": EVIDENCE_UNKNOWN,
        "source": "gap",
        "record_id": str(anchor.get("record_id") or ""),
    }


def _inferred_lines(ordered: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for index, record in enumerate(ordered):
        if str(record.get("kind")) != "P2_CHECK":
            continue
        for later in ordered[index + 1 :]:
            kind = str(later.get("kind"))
            if kind == "answer":
                break
            if kind == "alert":
                lines.append(
                    {
                        "time": parse_ts(later.get("occurred_at")).isoformat(),
                        "text_en": (
                            "No answer was recorded before the alert "
                            "(inferred from the check and alert records)."
                        ),
                        "text_bn": (
                            "সতর্কবার্তার আগে কোনো সাড়া রেকর্ড হয়নি "
                            "(খোঁজ ও সতর্কবার্তার রেকর্ড থেকে অনুমিত)।"
                        ),
                        "evidence": EVIDENCE_INFERRED,
                        "source": "voice+timer",
                        "record_id": str(record.get("record_id") or ""),
                    }
                )
                break
    return lines


def build_lines(
    records: list[dict[str, Any]], window_start: datetime, window_end: datetime
) -> list[dict[str, Any]]:
    ordered = order_records(records)
    if not ordered:
        return []
    lines: list[dict[str, Any]] = []
    gap_delta = timedelta(minutes=GAP_MINUTES)
    previous_time = window_start
    previous_record: dict[str, Any] | None = None
    for record in ordered:
        occurred = parse_ts(record.get("occurred_at"))
        if occurred - previous_time > gap_delta:
            anchor = previous_record if previous_record is not None else record
            lines.append(_gap_line(previous_time, occurred, anchor))
        english, bangla = record_text(record)
        lines.append(
            {
                "time": occurred.isoformat(),
                "text_en": english,
                "text_bn": bangla,
                "evidence": EVIDENCE_OBSERVED,
                "source": str(record.get("source", "")),
                "record_id": str(record.get("record_id") or ""),
            }
        )
        previous_time = occurred
        previous_record = record
    if previous_record is not None and window_end - previous_time > gap_delta:
        lines.append(_gap_line(previous_time, window_end, previous_record))
    lines.extend(_inferred_lines(ordered))
    lines.sort(key=lambda item: parse_ts(item.get("time")))
    return lines


def verify_lines(
    lines: list[dict[str, Any]], records: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    known_ids = {
        str(record.get("record_id"))
        for record in records
        if record.get("record_id") is not None
    }
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for line in lines:
        reasons: list[str] = []
        record_id = str(line.get("record_id") or "").strip()
        if not record_id:
            reasons.append("missing_record_id")
        elif record_id not in known_ids:
            reasons.append("unverified_record_id")
        if not str(line.get("time") or "").strip():
            reasons.append("missing_time")
        if line.get("evidence") not in EVIDENCE_LABELS:
            reasons.append("bad_evidence_label")
        if not str(line.get("source") or "").strip():
            reasons.append("missing_source")
        for key in ("text_en", "text_bn"):
            text = str(line.get(key) or "")
            if not text.strip():
                reasons.append(f"missing_{key}")
            elif has_diagnostic_language(text):
                reasons.append("diagnostic_language")
        if reasons:
            dropped.append({"line": line, "reasons": reasons})
        else:
            kept.append(line)
    return kept, dropped


def _template_result(
    lines: list[dict[str, Any]], window_start: str, window_end: str, reason: str
) -> dict[str, Any]:
    narrative = template_narrative(lines, window_start, window_end)
    return {
        **narrative,
        "writer": "fixed_template",
        "model_id": TEMPLATE_MODEL_ID,
        "template_fallback": True,
        "template_fallback_reason": reason,
    }


async def write_narrative(
    lines: list[dict[str, Any]],
    *,
    window_start: str,
    window_end: str,
    medgemma_base_url: str,
    medgemma_model: str,
    usage: TokenUsageRecorder | None = None,
    cache: AnswerCache | None = None,
) -> dict[str, Any]:
    recorder = usage if usage is not None else TokenUsageRecorder()
    evidence_text = json.dumps(lines, ensure_ascii=False)
    if not medgemma_base_url:
        started = time.monotonic()
        result = _template_result(
            lines,
            window_start,
            window_end,
            "No MedGemma endpoint is configured (MEDGEMMA_BASE_URL is empty); "
            "the fixed bilingual template was used.",
        )
        recorder.record(
            service="event_explanation",
            model=TEMPLATE_MODEL_ID,
            prompt_version=EXPLANATION_PROMPT_VERSION,
            evidence=lines,
            input_text=evidence_text,
            output_text=json.dumps(
                {
                    "narrative_en": result["narrative_en"],
                    "narrative_bn": result["narrative_bn"],
                },
                ensure_ascii=False,
            ),
            latency_ms=(time.monotonic() - started) * 1000.0,
            template_used=True,
        )
        return result
    prompt = (
        "Write a short non-diagnostic account of this incident for the family, "
        "in English and Bangla. Use only the verified lines below; do not add "
        "facts, diagnoses or medicine advice. Reply as JSON "
        '{"narrative_en": "...", "narrative_bn": "..."}. Lines: '
        + evidence_text
    )

    async def _call() -> tuple[str, dict[str, Any] | None]:
        async with httpx.AsyncClient(timeout=MEDGEMMA_TIMEOUT_S) as client:
            response = await client.post(
                f"{medgemma_base_url.rstrip('/')}/v1/chat/completions",
                json={
                    "model": medgemma_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.0,
                },
            )
            response.raise_for_status()
            body = response.json()
            content = str(body["choices"][0]["message"]["content"])
            usage_block = body.get("usage")
            return content, usage_block if isinstance(usage_block, dict) else None

    try:
        outcome = await run_cached_model_call(
            service="event_explanation",
            model=medgemma_model,
            prompt_version=EXPLANATION_PROMPT_VERSION,
            evidence=lines,
            input_text=prompt,
            call=_call,
            recorder=recorder,
            cache=cache,
        )
        parsed = json.loads(outcome.output)
        narrative_en = str(parsed["narrative_en"]).strip()
        narrative_bn = str(parsed["narrative_bn"]).strip()
        if not narrative_en or not narrative_bn:
            raise ValueError("empty model narrative")
        if has_diagnostic_language(narrative_en) or has_diagnostic_language(narrative_bn):
            raise ValueError("diagnostic language in model narrative")
        return {
            "narrative_en": narrative_en,
            "narrative_bn": narrative_bn,
            "writer": "medgemma",
            "model_id": medgemma_model,
            "template_fallback": False,
            "template_fallback_reason": "",
        }
    except Exception as exc:
        started = time.monotonic()
        result = _template_result(
            lines,
            window_start,
            window_end,
            f"MedGemma call failed ({exc}); the fixed bilingual template was used.",
        )
        recorder.record(
            service="event_explanation",
            model=TEMPLATE_MODEL_ID,
            prompt_version=EXPLANATION_PROMPT_VERSION,
            evidence=lines,
            input_text=prompt,
            output_text=json.dumps(
                {
                    "narrative_en": result["narrative_en"],
                    "narrative_bn": result["narrative_bn"],
                },
                ensure_ascii=False,
            ),
            latency_ms=(time.monotonic() - started) * 1000.0,
            template_used=True,
            error=str(exc),
        )
        return result


def build_graph(
    store: ExplanationStore,
    consent: ConsentReader,
    audit: AuditSink,
    *,
    medgemma_base_url: str = "",
    medgemma_model: str = DEFAULT_MEDGEMMA_MODEL,
    usage: TokenUsageRecorder | None = None,
    cache: AnswerCache | None = None,
) -> Any:
    from langgraph.graph import END, StateGraph

    graph = StateGraph(dict)  # type: ignore[type-var]

    async def check_alert(state: dict[str, Any]) -> dict[str, Any]:
        incident = await store.get_incident(str(state["incident_id"]))
        if incident is None:
            return {
                **state,
                "status": "blocked",
                "blocked": True,
                "block_reason": "incident_not_found",
            }
        patient_id = str(incident.get("patient_id", ""))
        alert_sent = bool(
            incident.get("cloud_dispatched") or incident.get("offline_dispatched")
        )
        if not alert_sent:
            alert_sent = await store.alert_record_exists(
                str(incident.get("event_id", "")), patient_id
            )
        if not alert_sent:
            return {
                **state,
                "status": "blocked",
                "blocked": True,
                "block_reason": "alert_not_sent",
                "patient_id": patient_id,
            }
        return {**state, "incident": incident, "patient_id": patient_id, "blocked": False}

    async def check_consent(state: dict[str, Any]) -> dict[str, Any]:
        status = str(await consent.status(state["patient_id"]))
        if status != "ACTIVE":
            return {
                **state,
                "status": "blocked",
                "blocked": True,
                "block_reason": f"consent_{status.lower()}",
                "consent_status": status,
            }
        return {**state, "consent_status": status}

    async def fetch_records(state: dict[str, Any]) -> dict[str, Any]:
        incident = state["incident"]
        alert_time = parse_ts(incident.get("created_at"))
        window_start = alert_time - timedelta(minutes=WINDOW_BEFORE_MIN)
        window_end = alert_time + timedelta(minutes=WINDOW_AFTER_MIN)
        records = await store.fetch_records(state["patient_id"], window_start, window_end)
        return {
            **state,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "records": records,
        }

    async def order_and_mark(state: dict[str, Any]) -> dict[str, Any]:
        ordered = order_records(state["records"])
        lines = build_lines(
            ordered, parse_ts(state["window_start"]), parse_ts(state["window_end"])
        )
        return {**state, "records": ordered, "lines": lines}

    async def write_explanation(state: dict[str, Any]) -> dict[str, Any]:
        narrative = await write_narrative(
            state["lines"],
            window_start=state["window_start"],
            window_end=state["window_end"],
            medgemma_base_url=medgemma_base_url,
            medgemma_model=medgemma_model,
            usage=usage,
            cache=cache,
        )
        return {**state, **narrative}

    async def verify(state: dict[str, Any]) -> dict[str, Any]:
        kept, dropped = verify_lines(state["lines"], state["records"])
        updated = {**state, "lines": kept, "dropped_lines": dropped}
        if dropped and state.get("writer") == "fixed_template":
            updated.update(
                template_narrative(kept, state["window_start"], state["window_end"])
            )
        return updated

    async def publish(state: dict[str, Any]) -> dict[str, Any]:
        record = await store.insert_explanation(
            incident_id=str(state["incident_id"]),
            patient_id=state["patient_id"],
            window_start=parse_ts(state["window_start"]),
            window_end=parse_ts(state["window_end"]),
            writer=state["writer"],
            model_id=state["model_id"],
            template_fallback=bool(state["template_fallback"]),
            template_fallback_reason=state["template_fallback_reason"],
            narrative_en=state["narrative_en"],
            narrative_bn=state["narrative_bn"],
            lines=state["lines"],
            dropped_lines=state["dropped_lines"],
            consent_status=state["consent_status"],
        )
        audit.append(
            {
                "action": "event_explanation_published",
                "incident_id": str(state["incident_id"]),
                "patient_id": state["patient_id"],
                "explanation_id": record.get("explanation_id"),
                "writer": state["writer"],
                "lines": len(state["lines"]),
                "dropped_lines": len(state["dropped_lines"]),
            }
        )
        return {**state, "explanation": record, "status": "published"}

    def route(state: dict[str, Any]) -> str:
        return "stop" if state.get("blocked") else "continue"

    graph.add_node("check_alert", check_alert)  # type: ignore[type-var]
    graph.add_node("check_consent", check_consent)  # type: ignore[type-var]
    graph.add_node("fetch_records", fetch_records)  # type: ignore[type-var]
    graph.add_node("order_and_mark", order_and_mark)  # type: ignore[type-var]
    graph.add_node("write_explanation", write_explanation)  # type: ignore[type-var]
    graph.add_node("verify", verify)  # type: ignore[type-var]
    graph.add_node("publish", publish)  # type: ignore[type-var]
    graph.set_entry_point("check_alert")
    graph.add_conditional_edges(
        "check_alert", route, {"stop": END, "continue": "check_consent"}
    )
    graph.add_conditional_edges(
        "check_consent", route, {"stop": END, "continue": "fetch_records"}
    )
    graph.add_edge("fetch_records", "order_and_mark")
    graph.add_edge("order_and_mark", "write_explanation")
    graph.add_edge("write_explanation", "verify")
    graph.add_edge("verify", "publish")
    graph.add_edge("publish", END)
    return graph.compile()


async def run_event_explanation(
    incident_id: str,
    *,
    store: ExplanationStore,
    consent: ConsentReader,
    audit: AuditSink,
    medgemma_base_url: str = "",
    medgemma_model: str = DEFAULT_MEDGEMMA_MODEL,
    usage: TokenUsageRecorder | None = None,
    cache: AnswerCache | None = None,
) -> dict[str, Any]:
    graph = build_graph(
        store,
        consent,
        audit,
        medgemma_base_url=medgemma_base_url,
        medgemma_model=medgemma_model,
        usage=usage,
        cache=cache,
    )
    result: dict[str, Any] = await graph.ainvoke({"incident_id": incident_id})
    return result
