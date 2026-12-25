"""Append-only hash-chained audit log for the event explanation service."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _hash(timestamp: str, prev_hash: str, entry: dict[str, Any]) -> str:
    payload = json.dumps(
        {"timestamp": timestamp, "prev_hash": prev_hash, "entry": entry},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class WormAuditLog:
    """Append-only hash-chained audit log (service-local, same design as the gates)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return "0" * 64
        last = ""
        with self.path.open("r", encoding="utf-8") as handle:
            for line in reversed(handle.readlines()):
                if line.strip():
                    last = line
                    break
        if not last:
            return "0" * 64
        return str(json.loads(last)["hash"])

    def append(self, entry: dict[str, Any]) -> str:
        timestamp = _now_iso()
        prev_hash = self._last_hash()
        record = {
            "timestamp": timestamp,
            "prev_hash": prev_hash,
            "entry": entry,
            "hash": _hash(timestamp, prev_hash, entry),
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        return str(record["hash"])

    def verify_chain(self) -> bool:
        if not self.path.exists():
            return True
        prev_hash = "0" * 64
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record = json.loads(line)
                if record["prev_hash"] != prev_hash:
                    return False
                expected = _hash(record["timestamp"], record["prev_hash"], record["entry"])
                if expected != record["hash"]:
                    return False
                prev_hash = record["hash"]
        return True
