from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
sys.path.insert(0, str(ROOT / "services" / "gateway_stage1"))
sys.path.insert(0, str(ROOT / "services" / "ai_governance"))

from bayesian_model import NightlyCUSUM  # noqa: E402
from governance_api import ConsentStore, WormAuditLog, create_app  # noqa: E402
from medgemma_pipeline.service import MedGemmaPipeline  # noqa: E402
from nightly_summary import (  # noqa: E402
    CUSUM_THRESHOLD,
    NightlyRestlessnessSummary,
    SavedNight,
)


def make_nights(values: list[float], flagged_days: set[int] | None = None) -> list[SavedNight]:
    flagged_days = flagged_days or set()
    return [
        SavedNight(day=index + 1, restlessness=value, flagged=(index + 1) in flagged_days)
        for index, value in enumerate(values)
    ]


def drift_values(count: int = 28) -> list[float]:
    return [1.0 if day < 14 else 1.0 + (day - 13) * 0.8 for day in range(count)]


class FakeClient:
    async def generate(self, prompt: str, json_schema: dict[str, Any]) -> dict[str, Any]:
        return {"summary_en": "ok en", "summary_bn": "ok bn"}


async def test_stable_nights_use_template() -> None:
    result = await NightlyRestlessnessSummary().run("p1", make_nights([1.0] * 28))
    assert result.severity == "P4"
    assert result.code == "NIGHTLY_RESTLESSNESS_STABLE"
    assert result.cusum_triggered is False
    assert result.reason == "no_important_change"
    assert result.nights_used == 28
    assert result.brief is not None
    assert result.brief["fallback_used"] is True
    assert result.brief["provenance_tag"] == "DETERMINISTIC_TEMPLATE_FALLBACK"


async def test_baseline_is_fit_before_day_14() -> None:
    result = await NightlyRestlessnessSummary().run("p1", make_nights([5.0] * 28))
    assert result.cusum_triggered is False
    assert abs(result.z_score) < 0.5


async def test_drift_triggers_cusum_and_stays_p4() -> None:
    result = await NightlyRestlessnessSummary().run("p1", make_nights(drift_values()))
    assert result.severity == "P4"
    assert result.code == "NIGHTLY_RESTLESSNESS_P4_BRIEF"
    assert result.cusum_triggered is True
    assert result.cusum_value >= 4.0
    assert result.reason == "client_unconfigured"
    assert result.brief is not None
    assert result.brief["fallback_used"] is True


async def test_drift_uses_llm_pipeline_when_configured() -> None:
    pipeline = MedGemmaPipeline(client=FakeClient())
    result = await NightlyRestlessnessSummary(pipeline=pipeline).run(
        "p1", make_nights(drift_values())
    )
    assert result.cusum_triggered is True
    assert result.brief is not None
    assert result.brief["fallback_used"] is False
    assert result.brief["provenance_tag"] == "MEDGEMMA_LOCAL_VLLM"


async def test_night_count_bounds() -> None:
    summary = NightlyRestlessnessSummary()
    ok = await summary.run("p1", make_nights([1.0] * 14))
    assert ok.nights_used == 14
    with pytest.raises(ValueError):
        await summary.run("p1", make_nights([1.0] * 13))
    capped = await summary.run("p1", make_nights([1.0] * 30))
    assert capped.nights_used == 28


async def test_flagged_episodes_are_skipped() -> None:
    flagged_days = set(range(15, 29))
    result = await NightlyRestlessnessSummary().run(
        "p1", make_nights(drift_values(), flagged_days)
    )
    assert result.skipped_flagged == 14
    assert result.cusum_triggered is False
    assert result.cusum_value == 0.0


def test_cusum_threshold_is_four() -> None:
    assert CUSUM_THRESHOLD == 4.0
    cusum = NightlyCUSUM(threshold=4.0)
    for _ in range(7):
        cusum.update(1.0)
    assert cusum.value == pytest.approx(3.5)
    assert cusum.triggered() is False
    cusum.update(1.0)
    assert cusum.value == pytest.approx(4.0)
    assert cusum.triggered() is True


@pytest.mark.parametrize("consent", ["REVOKED", "PROFILING_OPT_OUT", "UNKNOWN"])
async def test_non_active_consent_suppresses(consent: str) -> None:
    summary = NightlyRestlessnessSummary()
    for values in (drift_values(), [1.0] * 28):
        result = await summary.run("p1", make_nights(values), consent_status=consent)
        assert result.suppressed is True
        assert result.brief is None
        assert result.reason == "SUPPRESSED_PROFILING_OPT_OUT"


class FakeConn:
    def __init__(self, night_count: int, consent: str) -> None:
        self.night_rows = [
            {
                "night": datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=index),
                "restlessness": 1.0,
                "temp_c": 28.0,
                "t_i95_min": 15.0,
            }
            for index in range(night_count)
        ]
        self.consent = consent
        self.executed: list[tuple[Any, ...]] = []

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if "telemetry_epochs" in query:
            return self.night_rows
        return []

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        return {"consent_status": self.consent}

    async def execute(self, query: str, *args: Any) -> str:
        self.executed.append(args)
        return "UPDATE 1"


class FakePool:
    def __init__(self, night_count: int = 28, consent: str = "ACTIVE") -> None:
        self.conn = FakeConn(night_count, consent)

    def acquire(self) -> Any:
        conn = self.conn

        class _Ctx:
            async def __aenter__(self) -> FakeConn:
                return conn

            async def __aexit__(self, *exc: Any) -> bool:
                return False

        return _Ctx()


def make_app(tmp_path: Path, pool: FakePool) -> Any:
    return create_app(
        store=ConsentStore(),
        audit=WormAuditLog(tmp_path / "governance_audit.jsonl"),
        pg_pool=pool,
    )


async def test_endpoint_stable_summary(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakePool())
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = await client.get("/health")
            assert health.status_code == 200
            response = await client.post("/api/v1/nightly-summary/p1")
    assert response.status_code == 200
    body = response.json()
    assert body["severity"] == "P4"
    assert body["code"] == "NIGHTLY_RESTLESSNESS_STABLE"
    assert body["nights_used"] == 28
    assert body["brief"]["fallback_used"] is True


async def test_endpoint_short_history_is_422(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakePool(night_count=5))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/v1/nightly-summary/p1")
    assert response.status_code == 422


async def test_endpoint_revoked_consent_suppresses(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakePool(consent="REVOKED"))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/v1/nightly-summary/p1")
    assert response.status_code == 200
    body = response.json()
    assert body["suppressed"] is True
    assert body["brief"] is None


async def test_endpoint_revoke_writes_datetime_to_pg(tmp_path: Path) -> None:
    pool = FakePool()
    app = make_app(tmp_path, pool)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/v1/consent/p1/revoke")
    assert response.status_code == 200
    assert pool.conn.executed
    args = pool.conn.executed[-1]
    assert args[0] == "p1"
    assert args[1] == "REVOKED"
    assert isinstance(args[2], datetime)
