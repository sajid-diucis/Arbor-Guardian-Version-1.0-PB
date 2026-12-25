#!/usr/bin/env python3
"""Aggregate the model-call JSONL log into reports/token_usage.json.

Marks whether any real model ran (real_model_ran) versus cache reuse or
fixed-template output, and totals input/output/reused tokens and latency.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_LOG_PATH = "data/token_usage.jsonl"
DEFAULT_REPORT_PATH = "reports/token_usage.json"


def load_entries(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        entry = json.loads(line)
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _totals(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "calls": len(entries),
        "real_model_calls": sum(1 for entry in entries if entry.get("real_model_ran")),
        "cache_hits": sum(1 for entry in entries if entry.get("cache_hit")),
        "template_calls": sum(1 for entry in entries if entry.get("template_used")),
        "input_tokens": sum(int(entry.get("input_tokens", 0)) for entry in entries),
        "output_tokens": sum(int(entry.get("output_tokens", 0)) for entry in entries),
        "reused_tokens": sum(int(entry.get("reused_tokens", 0)) for entry in entries),
        "latency_ms": round(sum(float(entry.get("latency_ms", 0.0)) for entry in entries), 3),
    }


def build_report(entries: list[dict[str, Any]], log_path: Path) -> dict[str, Any]:
    by_service: dict[str, list[dict[str, Any]]] = {}
    by_model: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        by_service.setdefault(str(entry.get("service", "unknown")), []).append(entry)
        by_model.setdefault(str(entry.get("model", "unknown")), []).append(entry)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "log_path": str(log_path),
        "real_model_ran": any(entry.get("real_model_ran") for entry in entries),
        "totals": _totals(entries),
        "by_service": {name: _totals(rows) for name, rows in sorted(by_service.items())},
        "by_model": {name: _totals(rows) for name, rows in sorted(by_model.items())},
        "calls": entries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--log",
        default=os.getenv("TOKEN_USAGE_LOG_PATH", DEFAULT_LOG_PATH),
        help="model-call JSONL log path",
    )
    parser.add_argument("--out", default=DEFAULT_REPORT_PATH, help="report output path")
    args = parser.parse_args()
    log_path = Path(args.log)
    report = build_report(load_entries(log_path), log_path)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    totals = report["totals"]
    print(
        f"wrote {out_path}: calls={totals['calls']} real={totals['real_model_calls']} "
        f"cache_hits={totals['cache_hits']} templates={totals['template_calls']} "
        f"reused_tokens={totals['reused_tokens']} real_model_ran={report['real_model_ran']}"
    )


if __name__ == "__main__":
    main()
