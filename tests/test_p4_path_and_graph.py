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

from care_coordination.bandit_p4 import (  # noqa: E402
    BanditAction,
    BanditContext,
    BanditScopeError,
    ContextualBanditP4,
)
from care_coordination.drift_formatter import DriftObservation, render_drift_brief  # noqa: E402
from care_coordination.nudges import render_nudge  # noqa: E402
from care_coordination.p4_path import P4MessageCoordinator  # noqa: E402
from care_coordination.scope import P4ScopeError  # noqa: E402
from governance_api import ConsentStore, WormAuditLog, create_app  # noqa: E402
from neo4j_projector import Neo4jProjector  # noqa: E402
from nightly_summary import NightlyRestlessnessSummary, SavedNight  # noqa: E402


def make_observations() -> tuple[DriftObservation, ...]:
    return (
        DriftObservation(
            metric_key="restlessness_idx",
            baseline_mean=1.0,
            current_mean=2.0,
            direction="up",
        ),
    )


def drift_nights() -> list[SavedNight]:
    return [
        SavedNight(day=day + 1, restlessness=1.0 if day < 14 else 1.0 + (day - 13) * 0.8)
        for day in range(28)
    ]


def test_coordinator_composes_p4_messages() -> None:
    coordinator = P4MessageCoordinator()
    bundle = coordinator.compose(
        severity="P4",
        patient_id="p1",
        observations=make_observations(),
        nudge_kind="CHECK_IN",
        locale_hint="bn",
        hour_of_day=9,
    )
    assert bundle.severity == "P4"
    assert bundle.locale == "bn"
    assert bundle.digest_slot_local in ("08:00", "09:00", "10:00")
    assert bundle.ux_tone in ("calm", "concise", "detailed")
    assert bundle.drift_brief is not None
    assert bundle.drift_brief.sensor_keys == ("restlessness_idx",)
    assert bundle.drift_brief.art50_disclosure
    assert bundle.nudge is not None
    assert bundle.nudge.kind == "CHECK_IN"
    assert bundle.nudge.non_diagnostic_disclaimer is True


@pytest.mark.parametrize("severity", ["P1", "P2", "P3"])
def test_coordinator_rejects_non_p4(severity: str) -> None:
    with pytest.raises(P4ScopeError):
        P4MessageCoordinator().compose(severity=severity, patient_id="p1")


@pytest.mark.parametrize("severity", ["P1", "P2"])
def test_drift_formatter_rejects_acute_input(severity: str) -> None:
    with pytest.raises(P4ScopeError):
        render_drift_brief(make_observations(), severity=severity)


@pytest.mark.parametrize("severity", ["P1", "P2"])
def test_nudges_reject_acute_input(severity: str) -> None:
    with pytest.raises(P4ScopeError):
        render_nudge("CHECK_IN", severity=severity)


@pytest.mark.parametrize("severity", ["P1", "P2"])
def test_bandit_rejects_acute_input(severity: str) -> None:
    bandit = ContextualBanditP4()
    with pytest.raises(BanditScopeError):
        bandit.select(BanditContext(patient_id="p1", severity_scope=severity))


def test_bandit_select_and_update_cover_every_arm() -> None:
    bandit = ContextualBanditP4()
    context = BanditContext(patient_id="p1")
    decision = bandit.select(context)
    assert decision.digest_slot_local in ("08:00", "09:00", "10:00")
    for slot in ("08:00", "09:00", "10:00", "20:00", "21:00"):
        bandit.update(context, BanditAction("digest_time", slot), 1.0)
    for locale in ("bn", "en"):
        bandit.update(context, BanditAction("locale", locale), 0.5)
    for tone in ("calm", "concise", "detailed"):
        bandit.update(context, BanditAction("ux_tone", tone), 0.5)
    evening = bandit.select(BanditContext(patient_id="p1", hour_of_day=21))
    assert evening.digest_slot_local in ("20:00", "21:00")


async def test_nightly_summary_attaches_p4_messages() -> None:
    result = await NightlyRestlessnessSummary().run("p1", drift_nights())
    assert result.severity == "P4"
    assert result.cusum_triggered is True
    assert result.messages is not None
    assert result.messages["severity"] == "P4"
    assert result.messages["nudge"]["kind"] == "CHECK_IN"
    assert result.messages["drift_brief"]["sensor_keys"] == ("restlessness_idx",)


async def test_stable_nights_have_no_drift_or_nudge() -> None:
    nights = [SavedNight(day=day + 1, restlessness=1.0) for day in range(28)]
    result = await NightlyRestlessnessSummary().run("p1", nights)
    assert result.messages is not None
    assert result.messages["drift_brief"] is None
    assert result.messages["nudge"] is None


async def test_suppressed_summary_has_no_messages() -> None:
    result = await NightlyRestlessnessSummary().run(
        "p1", drift_nights(), consent_status="REVOKED"
    )
    assert result.suppressed is True
    assert result.messages is None


class FakeGraphSession:
    def __init__(self, graph: dict[str, Any]) -> None:
        self.graph = graph

    def __enter__(self) -> FakeGraphSession:
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False

    def run(self, query: str, **params: Any) -> None:
        graph = self.graph
        if "HAS_DEVICE" in query:
            graph["nodes"].add(("Patient", params["patient_id"]))
            graph["nodes"].add(("Device", params["device_id"]))
            graph["edges"].add(("HAS_DEVICE", params["patient_id"], params["device_id"]))
        elif "EXPERIENCED" in query:
            graph["nodes"].add(("Patient", params["patient_id"]))
            graph["nodes"].add(("Incident", params["incident_id"]))
            graph["edges"].add(("EXPERIENCED", params["patient_id"], params["incident_id"]))
            props = {"severity": params["severity"]}
            if "event_record" in query:
                props["source"] = "event_record"
            graph["incident_props"][params["incident_id"]] = props
        elif "HAS_RESPONDER" in query:
            graph["nodes"].add(("Patient", params["patient_id"]))
            graph["nodes"].add(("CaregiverTier", params["tier"]))
            graph["edges"].add(("HAS_RESPONDER", params["patient_id"], params["tier"]))
        elif "CREATE (n:CaregiverDraft" in query:
            graph["nodes"].add(("CaregiverDraft", params["note_id"]))
            graph["edges"].add(("HAS_DRAFT", params["patient_id"], params["note_id"]))
            graph["drafts"][params["note_id"]] = {
                "patient_id": params["patient_id"],
                "text": params["text"],
                "confirmed_by_human": False,
                "source": "model_suggestion" if "model_suggestion" in query else "",
            }
        elif "SET n.confirmed_by_human = true" in query:
            graph["drafts"][params["note_id"]].update(
                confirmed_by_human=True,
                confirmed_by=params["confirmed_by"],
            )
        else:
            raise AssertionError(f"unexpected cypher query: {query}")


class FakeGraphDriver:
    def __init__(self) -> None:
        self.graph: dict[str, Any] = {
            "nodes": set(),
            "edges": set(),
            "incident_props": {},
            "drafts": {},
        }

    def session(self) -> FakeGraphSession:
        return FakeGraphSession(self.graph)

    def track_a_snapshot(self) -> tuple[Any, ...]:
        return (
            frozenset(self.graph["nodes"]),
            frozenset(self.graph["edges"]),
            tuple(sorted(self.graph["incident_props"].items())),
        )


class FakeConn:
    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if "DISTINCT patient_id, device_id" in query:
            return [
                {"patient_id": "p1", "device_id": "d1"},
                {"patient_id": "p1", "device_id": "d2"},
            ]
        if "incident_id" in query and "safety_incidents" in query:
            return [
                {"patient_id": "p1", "incident_id": "i1", "severity": "P1"},
                {"patient_id": "p1", "incident_id": "i2", "severity": "P4"},
            ]
        if "caregiver_roster" in query:
            return [{"patient_id": "p1", "tier": "family"}]
        if "telemetry_epochs" in query:
            return [
                {
                    "night": datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=index),
                    "restlessness": 1.0,
                    "temp_c": 28.0,
                    "t_i95_min": 15.0,
                }
                for index in range(28)
            ]
        return []

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any] | None:
        return {"consent_status": "ACTIVE"}


class FakePool:
    def acquire(self) -> Any:
        conn = FakeConn()

        class _Ctx:
            async def __aenter__(self) -> FakeConn:
                return conn

            async def __aexit__(self, *exc: Any) -> bool:
                return False

        return _Ctx()


async def test_rebuild_from_records_is_idempotent() -> None:
    projector = Neo4jProjector()
    pool = FakePool()
    driver = FakeGraphDriver()
    first = await projector.replay_track_a(pool, driver)
    snapshot_after_first = driver.track_a_snapshot()
    second = await projector.replay_track_a(pool, driver)
    assert first == second
    assert driver.track_a_snapshot() == snapshot_after_first

    fresh = FakeGraphDriver()
    third = await projector.replay_track_a(pool, fresh)
    assert third == first
    assert fresh.track_a_snapshot() == snapshot_after_first


async def test_facts_come_from_event_records() -> None:
    driver = FakeGraphDriver()
    await Neo4jProjector().replay_track_a(FakePool(), driver)
    props = driver.graph["incident_props"]
    assert props["i1"] == {"severity": "P1", "source": "event_record"}
    assert props["i2"] == {"severity": "P4", "source": "event_record"}
    assert ("Patient", "p1") in driver.graph["nodes"]
    assert ("EXPERIENCED", "p1", "i1") in driver.graph["edges"]


async def test_drafts_stay_drafts_until_human_confirm() -> None:
    projector = Neo4jProjector()
    driver = FakeGraphDriver()
    pool = FakePool()
    await projector.replay_track_a(pool, driver)
    draft = projector.write_track_b_note(driver, "p1", "model suggestion text")
    note_id = draft["note_id"]
    assert draft["confirmed_by_human"] is False
    assert driver.graph["drafts"][note_id]["confirmed_by_human"] is False
    assert driver.graph["drafts"][note_id]["source"] == "model_suggestion"

    await projector.replay_track_a(pool, driver)
    assert driver.graph["drafts"][note_id]["confirmed_by_human"] is False

    with pytest.raises(ValueError):
        projector.confirm_track_b_note(driver, note_id, "   ")
    with pytest.raises(KeyError):
        projector.confirm_track_b_note(None, "missing-note", "nurse")

    confirmed = projector.confirm_track_b_note(driver, note_id, "nurse-rina")
    assert confirmed["confirmed_by_human"] is True
    assert confirmed["confirmed_by"] == "nurse-rina"
    assert driver.graph["drafts"][note_id]["confirmed_by_human"] is True


def make_app(tmp_path: Path, driver: FakeGraphDriver | None) -> Any:
    return create_app(
        store=ConsentStore(),
        audit=WormAuditLog(tmp_path / "governance_audit.jsonl"),
        pg_pool=FakePool(),
        neo4j_driver=driver,
    )


async def test_api_graph_replay_draft_confirm(tmp_path: Path) -> None:
    driver = FakeGraphDriver()
    app = make_app(tmp_path, driver)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            replay = await client.post("/api/v1/graph/replay")
            assert replay.status_code == 200
            assert replay.json()["rebuilt_from"] == "event_records"
            assert replay.json()["stats"]["incidents"] == 2

            draft = await client.post(
                "/api/v1/graph/drafts/p1", json={"text": "model suggestion"}
            )
            assert draft.status_code == 200
            note_id = draft.json()["note_id"]
            assert draft.json()["confirmed_by_human"] is False

            missing = await client.post(
                "/api/v1/graph/drafts/unknown/confirm", json={"confirmed_by": "nurse"}
            )
            assert missing.status_code == 404

            blank = await client.post(
                f"/api/v1/graph/drafts/{note_id}/confirm", json={"confirmed_by": " "}
            )
            assert blank.status_code == 422

            confirmed = await client.post(
                f"/api/v1/graph/drafts/{note_id}/confirm",
                json={"confirmed_by": "nurse-rina"},
            )
            assert confirmed.status_code == 200
            assert confirmed.json()["confirmed_by_human"] is True
            assert confirmed.json()["confirmed_by"] == "nurse-rina"


async def test_api_nightly_summary_drafts_model_brief(tmp_path: Path) -> None:
    driver = FakeGraphDriver()
    app = make_app(tmp_path, driver)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/v1/nightly-summary/p1")
            assert response.status_code == 200
            body = response.json()
            assert body["severity"] == "P4"
            assert body["messages"]["severity"] == "P4"
            draft = body["draft_note"]
            assert draft is not None
            assert draft["confirmed_by_human"] is False
            assert draft["source"] == "model_suggestion"
            assert driver.graph["drafts"][draft["note_id"]]["confirmed_by_human"] is False

            replay = await client.post("/api/v1/graph/replay")
            assert replay.status_code == 200
            assert driver.graph["drafts"][draft["note_id"]]["confirmed_by_human"] is False


async def test_api_nightly_summary_without_driver_has_no_draft(tmp_path: Path) -> None:
    app = make_app(tmp_path, None)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/v1/nightly-summary/p1")
            assert response.status_code == 200
            assert response.json()["draft_note"] is None
