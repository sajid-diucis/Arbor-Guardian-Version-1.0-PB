from __future__ import annotations

import pytest

from app.llm import CriticalPathViolation, summarize_wellness
from app.models import Severity
from tests.conftest import make_event


@pytest.mark.asyncio
async def test_llm_refuses_critical_path() -> None:
    for severity in (Severity.P1, Severity.P2):
        with pytest.raises(CriticalPathViolation):
            await summarize_wellness(make_event(severity=severity))


@pytest.mark.asyncio
async def test_llm_labels_noncritical_summary() -> None:
    summary = await summarize_wellness(make_event(severity=Severity.P4))
    assert summary.startswith("[EU AI Act Art. 50 disclosure]")
    assert "wellness" in summary.lower()
