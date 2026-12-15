from __future__ import annotations

from pathlib import Path

from app.audit import WormAuditLog


def test_worm_chain_verifies(tmp_path: Path) -> None:
    log = WormAuditLog(tmp_path / "audit.jsonl")
    log.append({"event_id": "a"})
    log.append({"event_id": "b"})
    assert log.verify_chain()


def test_worm_chain_detects_tamper(tmp_path: Path) -> None:
    log = WormAuditLog(tmp_path / "audit.jsonl")
    log.append({"event_id": "a"})
    log.append({"event_id": "b"})
    path = tmp_path / "audit.jsonl"
    lines = path.read_text().splitlines()
    lines[0] = lines[0].replace('"a"', '"z"')
    path.write_text("\n".join(lines) + "\n")
    assert not log.verify_chain()
