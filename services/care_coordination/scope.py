"""P4-only scope guard shared by the care-coordination message modules."""

from __future__ import annotations

SCOPE_P4 = "P4"


class P4ScopeError(RuntimeError):
    """Raised when a P4-only message module receives acute P1/P2 (or other) input."""


def ensure_p4(severity: str) -> None:
    if severity != SCOPE_P4:
        raise P4ScopeError(
            f"care-coordination messages are P4-only; got severity={severity}"
        )
