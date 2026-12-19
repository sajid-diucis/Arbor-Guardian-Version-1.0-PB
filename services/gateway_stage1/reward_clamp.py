from __future__ import annotations

from dataclasses import dataclass

T_I95_DEFAULT_MINUTES = 15.0
T_I95_FLOOR_MINUTES = 8.0
T_I95_CEILING_MINUTES = 120.0


class UnconfirmedProposalError(RuntimeError):
    """A Track-B T_i,95 proposal must be explicitly confirmed by a caregiver."""


class PolicyHashMismatchError(RuntimeError):
    """A proposal signed against a different policy must never be applied."""


@dataclass(frozen=True)
class Ti95Proposal:
    proposed_minutes: float
    policy_hash: str
    confirmed_by_human: bool
    source: str = "caregiver_track_b"


def clamp_t_i95_minutes(value: float) -> float:
    """Hard-clamp personalized bathroom-window proposals to the safety envelope."""
    return min(T_I95_CEILING_MINUTES, max(T_I95_FLOOR_MINUTES, float(value)))


def apply_t_i95_proposal(
    current_minutes: float, proposal: Ti95Proposal, active_policy_hash: str
) -> float:
    """Apply a caregiver-confirmed, policy-matched proposal only.

    Anti-reward-hacking invariants:
    - proposals must have `confirmed_by_human=True`;
    - proposals must carry the active `SAFETY_POLICY_HASH`;
    - values are clamped to [8, 120] so repeated Dismiss/accept loops cannot
      relax P1/P2 timing outside the hardcoded safety floor.
    """
    if not proposal.confirmed_by_human:
        raise UnconfirmedProposalError("T_i,95 proposal is not human-confirmed")
    if proposal.policy_hash != active_policy_hash:
        raise PolicyHashMismatchError(
            f"proposal policy_hash={proposal.policy_hash!r} != {active_policy_hash!r}"
        )
    del current_minutes
    return clamp_t_i95_minutes(proposal.proposed_minutes)


def dismissal_floor(current_minutes: float, dismissal_count: int) -> float:
    """Repeated caregiver Dismiss actions may shut off future suggestions but never
    lower the effective P1/P2 threshold below the hardcoded bathroom-window floor."""
    del dismissal_count
    return max(float(current_minutes), T_I95_FLOOR_MINUTES)
