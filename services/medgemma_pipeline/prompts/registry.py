from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TASK_P4_BRIEF = "p4_brief"
TASK_TRACK_B_DRAFT = "track_b_draft"
ALLOWED_TASKS = frozenset({TASK_P4_BRIEF, TASK_TRACK_B_DRAFT})
ALLOWED_LOCALES = frozenset({"bn", "en"})
ALLOWED_ROLES = frozenset({"user", "assistant"})
ALLOWED_EVIDENCE_REFS = frozenset({"z_score", "cusum_value", "t_i95_minutes", "heat_tier", "NONE"})

_SYSTEM_FILE_BY_TASK = {
    TASK_P4_BRIEF: "system_p4_brief.v1.md",
    TASK_TRACK_B_DRAFT: "system_track_b_draft.v1.md",
}
_SCHEMA_FILE_BY_TASK = {
    TASK_P4_BRIEF: "schemas/p4_brief_output.v1.json",
    TASK_TRACK_B_DRAFT: "schemas/track_b_draft.v1.json",
}
_DEFAULT_FEW_SHOT_CAP = 4


class PromptRegistryError(RuntimeError):
    """Raised when any prompt, few-shot, or schema file fails its pinned hash."""


@dataclass(frozen=True)
class HashMismatch:
    relative_path: str
    expected: str
    actual: str


class PromptRegistry:
    """Versioned, hash-pinned loader for auditable prompt assets."""

    def __init__(
        self,
        prompts_dir: str | Path | None = None,
        hashes_file: str | Path | None = None,
    ) -> None:
        self.prompts_dir = (
            Path(prompts_dir) if prompts_dir is not None else Path(__file__).resolve().parent
        )
        self.hashes_file = (
            Path(hashes_file) if hashes_file is not None else self.prompts_dir / "hashes.json"
        )

    def _hash_entries(self) -> dict[str, str]:
        raw = json.loads(self.hashes_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in raw.items()
        ):
            raise PromptRegistryError("hashes.json must be a flat object of string -> sha256")
        return raw

    @staticmethod
    def _sha256(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def verify(self) -> list[HashMismatch]:
        mismatches: list[HashMismatch] = []
        for relative_path, expected in sorted(self._hash_entries().items()):
            path = self.prompts_dir / relative_path
            if not path.is_file():
                mismatches.append(HashMismatch(relative_path, expected, "<MISSING>"))
                continue
            actual = self._sha256(path.read_bytes())
            if actual != expected:
                mismatches.append(HashMismatch(relative_path, expected, actual))
        return mismatches

    def verify_or_raise(self) -> None:
        mismatches = self.verify()
        if mismatches:
            detail = "; ".join(
                f"{item.relative_path} expected={item.expected[:12]} got={item.actual[:12]}"
                for item in mismatches
            )
            raise PromptRegistryError(f"prompt registry hash mismatch: {detail}")

    def _verified_bytes(self, relative_path: str) -> bytes:
        path = self.prompts_dir / relative_path
        if not path.is_file():
            raise PromptRegistryError(f"prompt asset missing: {path}")
        data = path.read_bytes()
        pinned = self._hash_entries().get(relative_path)
        if pinned is None:
            raise PromptRegistryError(f"prompt asset not pinned in hashes.json: {relative_path}")
        if self._sha256(data) != pinned:
            raise PromptRegistryError(f"prompt asset hash mismatch: {relative_path}")
        return data

    def load_prompt(self, task: str) -> str:
        if task not in ALLOWED_TASKS:
            raise PromptRegistryError(f"unsupported prompt task: {task}")
        relative_path = _SYSTEM_FILE_BY_TASK[task]
        return self._verified_bytes(relative_path).decode("utf-8")

    def prompt_version(self, task: str) -> str:
        if task not in ALLOWED_TASKS:
            raise PromptRegistryError(f"unsupported prompt task: {task}")
        entries = self._hash_entries()
        system_hash = entries.get(_SYSTEM_FILE_BY_TASK[task], "unpinned")
        return f"{task}:{system_hash[:16]}"

    def load_json_schema(self, task: str) -> dict[str, Any]:
        if task not in ALLOWED_TASKS:
            raise PromptRegistryError(f"unsupported schema task: {task}")
        relative_path = _SCHEMA_FILE_BY_TASK[task]
        schema = json.loads(self._verified_bytes(relative_path).decode("utf-8"))
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise PromptRegistryError(f"schema is not an object type: {relative_path}")
        return schema

    def load_few_shots(
        self, task: str, locale: str, cap: int = _DEFAULT_FEW_SHOT_CAP
    ) -> tuple[dict[str, str], ...]:
        if task not in ALLOWED_TASKS:
            raise PromptRegistryError(f"unsupported few-shot task: {task}")
        if locale not in ALLOWED_LOCALES:
            raise PromptRegistryError(f"unsupported locale: {locale}")
        rows: list[dict[str, str]] = []
        for line in self._verified_bytes("few_shot_examples.v1.jsonl").decode("utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if not isinstance(item, dict):
                raise PromptRegistryError("few-shot line is not a JSON object")
            if item.get("task") != task or item.get("locale") != locale:
                continue
            role = item.get("role")
            if role not in ALLOWED_ROLES:
                raise PromptRegistryError(f"invalid few-shot role: {role}")
            content = item.get("content")
            if not isinstance(content, str) or not content.strip():
                raise PromptRegistryError("few-shot content must be a non-empty string")
            rows.append({"role": str(role), "content": content.strip()})
            if len(rows) >= cap:
                break
        return tuple(rows)

    def render_prompt(self, task: str, locale: str, context: dict[str, Any]) -> str:
        system = self.load_prompt(task).rstrip()
        examples = self.load_few_shots(task, locale)
        lines = ["[SYSTEM]", system, "[END_SYSTEM]", ""]
        if examples:
            lines.extend(["[FEW_SHOT]"])
            for example in examples:
                lines.append(f"{example['role']}: {example['content']}")
            lines.append("[END_FEW_SHOT]")
            lines.append("")
        lines.extend(
            [
                "[USER]",
                f"Locale: {locale}",
                "Stage 1 context (JSON):",
                json.dumps(context, ensure_ascii=False, sort_keys=True),
                "Respond with JSON matching the pinned output schema; no markdown fences.",
                "[END_USER]",
            ]
        )
        return "\n".join(lines)


def verify_evidence_references(draft: dict[str, Any]) -> tuple[str, ...]:
    """Deterministic evidence-reference audit for Track-B draft outputs."""
    errors: list[str] = []
    if draft.get("status") != "DRAFT_PENDING_HUMAN_CONFIRM":
        errors.append("status must be DRAFT_PENDING_HUMAN_CONFIRM")
    if draft.get("confirmed_by_human") is not False:
        errors.append("confirmed_by_human must be false")
    properties = draft.get("properties")
    if not isinstance(properties, dict):
        errors.append("properties must be an object")
        return tuple(errors)
    evidence_ref = properties.get("evidence_ref")
    if evidence_ref not in ALLOWED_EVIDENCE_REFS:
        errors.append(
            f"properties.evidence_ref must be one of {sorted(ALLOWED_EVIDENCE_REFS)}"
        )
    return tuple(errors)
