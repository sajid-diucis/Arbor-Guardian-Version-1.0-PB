from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))
sys.path.insert(0, str(ROOT / "services" / "ai_governance"))

from care_coordination.bedside_voice_state import P2CheckVoiceDialog  # noqa: E402
from mcp_servers import AiGovernanceContext, consent_policy  # noqa: E402
from research_track.semg_gate import (  # noqa: E402
    NighttimeSemgBlockedError,
    assert_semg_allowed,
    evaluate_semg_gate,
)
from reward_clamp import (  # noqa: E402
    T_I95_FLOOR_MINUTES,
    PolicyHashMismatchError,
    Ti95Proposal,
    UnconfirmedProposalError,
    apply_t_i95_proposal,
    clamp_t_i95_minutes,
)


def test_ti95_proposal_requires_human_confirmation() -> None:
    proposal = Ti95Proposal(
        proposed_minutes=6.0,
        policy_hash="sha256:p",
        confirmed_by_human=False,
    )
    with pytest.raises(UnconfirmedProposalError):
        apply_t_i95_proposal(15.0, proposal, "sha256:p")


def test_ti95_proposal_rejects_policy_hash_mismatch() -> None:
    proposal = Ti95Proposal(
        proposed_minutes=14.0,
        policy_hash="sha256:stale",
        confirmed_by_human=True,
    )
    with pytest.raises(PolicyHashMismatchError):
        apply_t_i95_proposal(15.0, proposal, "sha256:live")


def test_ti95_proposal_is_hard_clamped_to_safety_floor() -> None:
    proposal = Ti95Proposal(
        proposed_minutes=2.0,
        policy_hash="sha256:live",
        confirmed_by_human=True,
    )
    assert apply_t_i95_proposal(15.0, proposal, "sha256:live") == T_I95_FLOOR_MINUTES
    assert clamp_t_i95_minutes(999.0) == 120.0


def test_semg_nighttime_and_in_bed_hard_block() -> None:
    assert evaluate_semg_gate("ATTENDED_DAYTIME", False, True).allowed is False
    assert evaluate_semg_gate("ATTENDED_DAYTIME", True, False).allowed is False
    assert evaluate_semg_gate("ATTENDED_DAYTIME", False, False).allowed is True
    with pytest.raises(NighttimeSemgBlockedError):
        assert_semg_allowed("ATTENDED_DAYTIME", True, False)


class FakeConsentRedis:
    def __init__(self, status: str) -> None:
        self.status = status.encode("utf-8")

    async def get(self, key: str) -> bytes:
        assert key == "consent:p1"
        return self.status


async def test_rag_retrieval_blocked_for_revoked_and_opt_out() -> None:
    for status in ("REVOKED", "PROFILING_OPT_OUT"):
        ctx = AiGovernanceContext(redis_client=FakeConsentRedis(status))
        with pytest.raises(PermissionError):
            await consent_policy(ctx, "p1", "RAG_RETRIEVAL")


def test_zero_llm_static_import_isolation_across_p1_p2_paths() -> None:
    critical_files = (
        ROOT / "services" / "ingestion_adapter.py",
        ROOT / "services" / "gateway_stage1" / "policy_engine.py",
        ROOT / "services" / "gateway_stage1" / "stage1_worker.py",
        ROOT / "services" / "gateway_stage1" / "reward_clamp.py",
        ROOT / "services" / "gateway_safety_gate" / "local_safety_gate.py",
        ROOT / "services" / "gateway_safety_gate" / "gsm_failover.py",
        ROOT / "services" / "cloud_fast_track" / "actuation_worker.py",
        ROOT / "services" / "cloud_fast_track" / "fast_track_api.py",
    )
    forbidden = ("care_coordination", "research_track", "medgemma", "voice_asr", "langgraph")
    for path in critical_files:
        text = path.read_text(encoding="utf-8").lower()
        for token in forbidden:
            assert token not in text, f"{token} leakage in {path}"


def test_p2_check_voice_dialog_timeout_escalates_to_p1() -> None:
    dialog = P2CheckVoiceDialog(timeout_seconds=90.0)
    prompt = dialog.start("session-1", started_at_s=1_000.0)
    decision = dialog.evaluate(prompt, now_s=1_100.0, response_intent="NONE")
    assert decision.outcome == "ESCALATE_P1"
    assert decision.severity == "P1"


def test_p2_check_voice_dialog_helpful_reply_resolves_safely() -> None:
    dialog = P2CheckVoiceDialog()
    prompt = dialog.start("session-2", started_at_s=0.0)
    decision = dialog.evaluate(prompt, now_s=12.0, response_intent="WATER")
    assert decision.outcome == "P2_CHECK_RESOLVED"
    assert decision.severity == "P2_CHECK"
