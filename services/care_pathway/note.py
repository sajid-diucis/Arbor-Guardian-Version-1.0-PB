"""Fixed-template referral note builder.

Every fact line carries a record_id. A fact with no record is shown as
"not known" and never invented. No diagnosis, no medicine advice.
"""
from __future__ import annotations

import json
from typing import Any

NOT_KNOWN_EN = "not known"
NOT_KNOWN_BN = "তথ্য নেই"


def line(record_id: str | None, text_en: str, text_bn: str) -> dict[str, Any]:
    if record_id is None or (isinstance(record_id, str) and not record_id.strip()):
        return {
            "record_id": None,
            "fact_type": "NOT_KNOWN",
            "text_en": f"{text_en}: {NOT_KNOWN_EN}",
            "text_bn": f"{text_bn}: {NOT_KNOWN_BN}",
        }
    return {
        "record_id": record_id,
        "fact_type": "OBSERVED",
        "text_en": text_en,
        "text_bn": text_bn,
    }


def build_referral_lines(
    *,
    intake: dict[str, Any],
    incident: dict[str, Any] | None,
    records: list[dict[str, Any]],
    level: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    intake_id = str(intake.get("intake_id", "")) or None

    name = intake.get("name") or NOT_KNOWN_EN
    age = intake.get("age_years")
    language = intake.get("language") or NOT_KNOWN_EN
    lines.append(
        line(
            intake_id,
            f"Person: {name}, age {age if age is not None else NOT_KNOWN_EN}, "
            f"language {language}",
            f"রোগী: {name}, বয়স {age if age is not None else NOT_KNOWN_BN}, "
            f"ভাষা {language}",
        )
    )

    contacts = intake.get("contacts") or []
    if isinstance(contacts, list) and contacts and isinstance(contacts[0], dict):
        contact_name = contacts[0].get("name") or NOT_KNOWN_EN
        contact_phone = contacts[0].get("phone") or NOT_KNOWN_EN
    else:
        contact_name = NOT_KNOWN_EN
        contact_phone = NOT_KNOWN_EN
    lines.append(
        line(
            intake_id,
            f"Family contact: {contact_name}, {contact_phone}",
            f"পরিবারের যোগাযোগ: {contact_name}, {contact_phone}",
        )
    )

    for record in records:
        lines.append(
            line(
                str(record.get("record_id")),
                f"At {str(record.get('occurred_at') or NOT_KNOWN_EN)}: "
                f"{record.get('source')} {record.get('kind')}",
                f"সময় {str(record.get('occurred_at') or NOT_KNOWN_BN)}: "
                f"{record.get('source')} {record.get('kind')}",
            )
        )

    level_id = str(level.get("level_id", "")) if level else None
    lines.append(
        line(
            level_id,
            f"Level: {level.get('severity') if level else NOT_KNOWN_EN} "
            f"(rule {level.get('rule_set') if level else NOT_KNOWN_EN})",
            f"স্তর: {level.get('severity') if level else NOT_KNOWN_BN} "
            f"(নিয়ম {level.get('rule_set') if level else NOT_KNOWN_BN})",
        )
    )

    answer = next((r for r in records if str(r.get("kind", "")) in {"P2_CHECK", "answer"}), None)
    lines.append(
        line(
            str(answer.get("record_id")) if answer else None,
            f"Person answered: {_answer_text(answer, 'en')}",
            f"রোগীর উত্তর: {_answer_text(answer, 'bn')}",
        )
    )

    responder = next((r for r in records if str(r.get("kind", "")) in {"contact", "reply"}), None)
    lines.append(
        line(
            str(responder.get("record_id")) if responder else None,
            f"Who responded: {_responder_text(responder, 'en')}",
            f"কে সাড়া দিয়েছেন: {_responder_text(responder, 'bn')}",
        )
    )

    conditions = intake.get("conditions_text") or ""
    allergies = intake.get("allergies_text") or ""
    lines.append(
        line(
            intake_id,
            f"Conditions (reported by family): {conditions or NOT_KNOWN_EN}",
            f"শারীরিক অবস্থা (পরিবারের ভাষ্য): {conditions or NOT_KNOWN_BN}",
        )
    )
    lines.append(
        line(
            intake_id,
            f"Allergies (reported by family): {allergies or NOT_KNOWN_EN}",
            f"অ্যালার্জি (পরিবারের ভাষ্য): {allergies or NOT_KNOWN_BN}",
        )
    )

    question = intake.get("family_question") or ""
    lines.append(
        line(
            intake_id,
            f"Family question for the doctor: {question or NOT_KNOWN_EN}",
            f"ডাক্তারের জন্য পরিবারের প্রশ্ন: {question or NOT_KNOWN_BN}",
        )
    )
    return lines


def _payload(record: dict[str, Any]) -> dict[str, Any]:
    raw = record.get("payload") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _answer_text(answer: dict[str, Any] | None, locale: str) -> str:
    if not answer:
        return NOT_KNOWN_EN if locale == "en" else NOT_KNOWN_BN
    payload = _payload(answer)
    intent = payload.get("response_intent") or payload.get("text") or NOT_KNOWN_EN
    return str(intent)


def _responder_text(responder: dict[str, Any] | None, locale: str) -> str:
    if not responder:
        return NOT_KNOWN_EN if locale == "en" else NOT_KNOWN_BN
    payload = _payload(responder)
    contact = payload.get("contact_id") or payload.get("phone") or NOT_KNOWN_EN
    status = payload.get("status") or "attempted"
    return f"{contact} ({status})"


def drop_unrecorded_observed(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove OBSERVED lines that lost their record ID, keep NOT_KNOWN lines."""
    return [item for item in lines if item["fact_type"] != "OBSERVED" or item["record_id"]]


def explanation_note_lines(explanation: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Append the published event account to the referral note, line by line."""
    if not explanation:
        return []
    explanation_id = str(explanation.get("explanation_id", "")).strip()
    writer = str(explanation.get("writer", "fixed_template"))
    lines: list[dict[str, Any]] = [
        {
            "record_id": explanation_id or None,
            "fact_type": "INFERRED",
            "text_en": f"Event account ({writer}): {explanation.get('narrative_en', '')}",
            "text_bn": f"ঘটনার বিবরণ ({writer}): {explanation.get('narrative_bn', '')}",
        }
    ]
    for item in explanation.get("lines", []):
        record_id = str(item.get("record_id") or "").strip()
        evidence = str(item.get("evidence", "Unknown"))
        lines.append(
            {
                "record_id": record_id or None,
                "fact_type": evidence.upper(),
                "text_en": f"At {item.get('time')}: {item.get('text_en')} [{evidence}]",
                "text_bn": f"সময় {item.get('time')}: {item.get('text_bn')} [{evidence}]",
            }
        )
    return lines
