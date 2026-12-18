from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MIN_REFUSAL_RATIO = 0.20
ALLOWED_LOCALES = {"bn", "en"}

_PHONE_RE = re.compile(r"(?<!\d)(?:\+?880|0)1[3-9]\d{8}(?!\d)")
_NID_RE = re.compile(r"(?<!\d)(?:\d{17}|\d{10})(?!\d)")
_SOURCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")

REQUIRED_FIELDS = ("locale", "intent", "prompt", "completion", "refusal", "source")


@dataclass(frozen=True)
class ValidationReport:
    records: int
    refusals: int
    refusal_ratio: float
    errors: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.errors and self.refusal_ratio >= MIN_REFUSAL_RATIO


def _phi_error(context: str) -> bool:
    return bool(_PHONE_RE.search(context) or _NID_RE.search(context))


def _validate_record(index: int, record: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    missing = [field for field in REQUIRED_FIELDS if field not in record]
    if missing:
        errors.append(f"record {index}: missing fields {missing}")
        return errors
    if record.get("locale") not in ALLOWED_LOCALES:
        errors.append(f"record {index}: unsupported locale {record.get('locale')!r}")
    if not isinstance(record.get("refusal"), bool):
        errors.append(f"record {index}: 'refusal' must be a boolean")
    source = str(record.get("source", ""))
    if not _SOURCE_RE.fullmatch(source):
        errors.append(
            f"record {index}: source must be a non-empty token matching [A-Za-z0-9_./-]+"
        )
    if record.get("has_phi") is True:
        errors.append(f"record {index}: has_phi=true is forbidden")
    prompt, completion = str(record.get("prompt", "")), str(record.get("completion", ""))
    if _phi_error(prompt):
        errors.append(f"record {index}: prompt contains raw PHI (phone/NID)")
    if _phi_error(completion):
        errors.append(f"record {index}: completion contains raw PHI (phone/NID)")
    return errors


def validate_file(path: str | Path) -> ValidationReport:
    records = 0
    refusals = 0
    errors: list[str] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append(f"line {lineno}: invalid JSON: {exc}")
                continue
            records += 1
            if record.get("refusal") is True:
                refusals += 1
            errors.extend(_validate_record(lineno, record))
    ratio = refusals / records if records else 0.0
    if ratio < MIN_REFUSAL_RATIO:
        errors.append(
            f"refusal ratio {ratio:.1%} below required {MIN_REFUSAL_RATIO:.0%}"
        )
    return ValidationReport(records, refusals, ratio, tuple(errors))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate MedGemma JSONL dataset schema")
    parser.add_argument("--validate", required=True, help="path to the JSONL dataset")
    args = parser.parse_args(argv)
    report = validate_file(args.validate)
    print(f"records={report.records} refusals={report.refusals} "
          f"refusal_ratio={report.refusal_ratio:.1%}")
    if report.ok:
        print("dataset validation PASSED")
        return 0
    for error in report.errors:
        print(f"ERROR: {error}")
    print("dataset validation FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
