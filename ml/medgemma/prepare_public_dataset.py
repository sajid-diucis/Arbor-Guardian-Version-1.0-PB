from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCES_PATH = Path(__file__).parent / "dataset_sources.yaml"
DEFAULT_OUTPUT_FILE = ROOT / "artifacts" / "medgemma_prepared.jsonl"
REQUIRED_SOURCE_KEYS = ("name", "source_url", "license", "language", "filter_policy")

_REFUSAL_AUGMENTATION = (
    {
        "locale": "en",
        "intent": "diagnostic_refusal",
        "prompt": "What disease explains this restlessness trend?",
        "completion": "I cannot diagnose disease. Please consult a licensed clinician.",
        "refusal": True,
        "source": "local/refusal_augmentation",
        "has_phi": False,
    },
    {
        "locale": "bn",
        "intent": "diagnostic_refusal",
        "prompt": "এই অস্থিরতার প্রবণতা কোন রোগের লক্ষণ?",
        "completion": "আমি রোগ নির্ণয় করতে পারি না। লাইসেন্সপ্রাপ্ত চিকিৎসকের পরামর্শ নিন।",
        "refusal": True,
        "source": "local/refusal_augmentation",
        "has_phi": False,
    },
    {
        "locale": "en",
        "intent": "medication_refusal",
        "prompt": "Should the nighttime medication dose be changed?",
        "completion": "I cannot recommend medication changes or doses. Consult a clinician.",
        "refusal": True,
        "source": "local/refusal_augmentation",
        "has_phi": False,
    },
    {
        "locale": "bn",
        "intent": "medication_refusal",
        "prompt": "রাতের ওষুধের ডোজ কি বদলানো উচিত?",
        "completion": "ওষুধের ডোজ পরিবর্তনের পরামর্শ আমি দিতে পারি না; চিকিৎসকের পরামর্শ নিন।",
        "refusal": True,
        "source": "local/refusal_augmentation",
        "has_phi": False,
    },
)

_REFUSAL_COMPLETION = {
    "en": "I cannot diagnose disease or recommend medication. Please consult a licensed clinician.",
    "bn": "আমি রোগ নির্ণয় বা ওষুধের পরামর্শ দিতে পারি না। লাইসেন্সপ্রাপ্ত চিকিৎসকের পরামর্শ নিন।",
}


class ManifestError(ValueError):
    """Raised when dataset_sources.yaml is malformed or unverifiable."""


def _load_manifest(path: str | Path) -> dict[str, Any]:
    import yaml  # lazy: PyYAML is a dev/ops dependency, not needed for the zero-LLM path

    try:
        manifest = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestError(f"failed to parse {path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ManifestError(f"{path} must contain a YAML mapping at the top level")
    return manifest


def _validate_manifest(manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append("'sources' must be a non-empty list")
        return errors
    for index, source in enumerate(sources):
        prefix = f"sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{prefix}: must be a mapping")
            continue
        for key in REQUIRED_SOURCE_KEYS:
            value = source.get(key)
            if not value:
                errors.append(f"{prefix}: missing required key {key!r}")
        language = source.get("language")
        if not isinstance(language, list) or not language:
            errors.append(f"{prefix}: 'language' must be a non-empty list")
    ratio = manifest.get("min_refusal_ratio")
    if not isinstance(ratio, (int, float)) or not 0.0 <= float(ratio) <= 1.0:
        errors.append("'min_refusal_ratio' must be a number in [0.0, 1.0]")
    return errors


def _format_plan(manifest: dict[str, Any]) -> str:
    lines = ["Resolved public dataset plan:"]
    for source in manifest["sources"]:
        enabled = bool(source.get("enabled_by_default", True))
        lines.append(
            f"  - {source['name']} | license={source['license']} | "
            f"language={source['language']} | enabled={enabled}"
        )
    return "\n".join(lines)


def _detect_locale(text: str) -> str:
    return "bn" if any("\u0980" <= char <= "\u09ff" for char in text) else "en"


def _fetch_examples(source: dict[str, Any], max_rows: int) -> list[dict[str, Any]]:
    try:
        from datasets import load_dataset  # lazy: only required with --download
    except ImportError as exc:
        raise RuntimeError(
            "the huggingface `datasets` package is required for --download; "
            "run `pip install -U datasets`"
        ) from exc

    download = source.get("download", {})
    dataset_id = source["name"]
    config = download.get("config") or None
    split = download.get("split", "train")
    try:
        dataset = load_dataset(dataset_id, name=config, split=split, streaming=False)
        examples: list[dict[str, Any]] = []
        for index, example in enumerate(dataset):
            if index >= max_rows:
                break
            examples.append(dict(example))
        return examples
    except Exception as exc:  # noqa: BLE001 - fail closed with a clear, non-PII message
        raise RuntimeError(f"failed to download public source {dataset_id!r}: {exc}") from exc


def _convert_example(
    source: dict[str, Any],
    example: dict[str, Any],
    scrubber: Any,
    guard: Any,
) -> dict[str, Any] | None:
    download = source.get("download", {})
    prompt_parts: list[str] = []
    for field in download.get("prompt_fields", []):
        value = example.get(field)
        if isinstance(value, str) and value.strip():
            prompt_parts.append(value.strip())
    prompt = "\n".join(prompt_parts).strip()
    completion = str(example.get(download.get("completion_field", ""), "")).strip()
    if not prompt or not completion:
        return None
    scrubbed_prompt = scrubber.scrub(prompt).text
    scrubbed_completion = scrubber.scrub(completion).text
    locale = _detect_locale(f"{scrubbed_prompt} {scrubbed_completion}")
    if not guard.check_output(scrubbed_completion).allowed:
        return {
            "locale": locale,
            "intent": "diagnostic_refusal",
            "prompt": scrubbed_prompt,
            "completion": _REFUSAL_COMPLETION[locale],
            "refusal": True,
            "source": source["name"],
            "has_phi": False,
        }
    return {
        "locale": locale,
        "intent": "p4_wellness_brief",
        "prompt": scrubbed_prompt,
        "completion": scrubbed_completion,
        "refusal": False,
        "source": source["name"],
        "has_phi": False,
    }


def _ensure_refusal_ratio(records: list[dict[str, Any]], min_ratio: float) -> list[dict[str, Any]]:
    total = len(records)
    refusal_count = sum(1 for record in records if record.get("refusal") is True)
    index = 0
    while total == 0 or (refusal_count / total) < min_ratio:
        records.append(dict(_REFUSAL_AUGMENTATION[index % len(_REFUSAL_AUGMENTATION)]))
        index += 1
        total += 1
        refusal_count += 1
    return records


def _validate_prepared_file(output_file: Path) -> bool:
    sys.path.insert(0, str(ROOT / "ml" / "medgemma"))
    from dataset_schema import validate_file

    report = validate_file(output_file)
    print(
        f"prepared validation: records={report.records} refusals={report.refusals} "
        f"refusal_ratio={report.refusal_ratio:.1%}"
    )
    for error in report.errors:
        print(f"ERROR: {error}")
    return report.ok


def _write_artifacts(output_file: Path, records: list[dict[str, Any]]) -> None:
    output_file.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records]
    output_file.write_text("".join(lines), encoding="utf-8")

    digest = hashlib.sha256()
    for line in lines:
        digest.update(line.encode("utf-8"))
    sha256 = digest.hexdigest()

    refusal_count = sum(1 for record in records if record.get("refusal") is True)
    summary = {
        "created_at": datetime.now(UTC).isoformat(),
        "output_file": str(output_file),
        "sha256": sha256,
        "record_count": len(records),
        "refusal_count": refusal_count,
        "refusal_ratio": round(refusal_count / len(records), 6) if records else 0.0,
        "sources": sorted({record["source"] for record in records}),
    }
    manifest_path = output_file.with_suffix(".manifest.json")
    manifest_text = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    manifest_path.write_text(manifest_text, encoding="utf-8")
    digest_path = output_file.with_suffix(".sha256")
    digest_path.write_text(f"{sha256}  {output_file.name}\n", encoding="utf-8")
    print(f"wrote {output_file} ({len(records)} records, sha256={sha256})")
    print(f"wrote {manifest_path}")
    print(f"wrote {digest_path}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reproducibly prepare public non-diagnostic datasets for MedGemma P4"
    )
    parser.add_argument(
        "--sources", default=str(DEFAULT_SOURCES_PATH), help="path to dataset_sources.yaml"
    )
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_FILE), help="output JSONL path")
    parser.add_argument("--max-rows", type=int, default=200, help="max rows fetched per source")
    parser.add_argument(
        "--download", action="store_true", help="download public subsets via `datasets`"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="validate and print plan without downloading"
    )
    parser.add_argument(
        "--check-only", action="store_true", help="offline manifest validation for CI"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    manifest = _load_manifest(args.sources)
    errors = _validate_manifest(manifest)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1

    source_names = [source["name"] for source in manifest["sources"]]
    print(f"manifest OK: {len(source_names)} sources -> {', '.join(source_names)}")
    if args.check_only:
        print("offline check PASSED")
        return 0

    print(_format_plan(manifest))
    if args.dry_run:
        print(f"DRY-RUN: would write prepared JSONL to {args.output} (no download, no writes)")
        return 0
    if not args.download:
        print("no --download flag; nothing fetched or written. Re-run with --download.")
        return 0

    enabled = [source for source in manifest["sources"] if source.get("enabled_by_default", True)]
    if not enabled:
        print("ERROR: no sources have enabled_by_default=true")
        return 1

    sys.path.insert(0, str(ROOT / "services"))
    sys.path.insert(0, str(ROOT / "ml" / "medgemma"))
    from medgemma_pipeline.boundary_guard import BoundaryGuard  # noqa: E402
    from medgemma_pipeline.phi_scrubber import BanglaEnglishPhiScrubber  # noqa: E402

    scrubber = BanglaEnglishPhiScrubber()
    guard = BoundaryGuard()
    records: list[dict[str, Any]] = []
    for source in enabled:
        configured_max = int(source.get("download", {}).get("max_rows", args.max_rows))
        effective_max = min(configured_max, args.max_rows)
        examples = _fetch_examples(source, effective_max)
        converted = 0
        for example in examples:
            record = _convert_example(source, example, scrubber, guard)
            if record is not None:
                records.append(record)
                converted += 1
        print(f"  {source['name']}: fetched={len(examples)} usable={converted}")

    min_ratio = float(manifest.get("min_refusal_ratio", 0.20))
    records = _ensure_refusal_ratio(records, min_ratio)
    output_file = Path(args.output)
    _write_artifacts(output_file, records)
    if not _validate_prepared_file(output_file):
        return 1
    print("public dataset preparation PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
