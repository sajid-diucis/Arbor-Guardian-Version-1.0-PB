from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

_SERVICES_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICES_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICES_ROOT))
_STAGE1_ROOT = _SERVICES_ROOT / "gateway_stage1"
if str(_STAGE1_ROOT) not in sys.path:
    sys.path.insert(0, str(_STAGE1_ROOT))

from bayesian_model import HierarchicalBayesianModel, NightlyCUSUM  # noqa: E402
from care_coordination.drift_formatter import DriftObservation  # noqa: E402
from care_coordination.p4_path import P4MessageCoordinator  # noqa: E402
from medgemma_pipeline.schemas import MedGemmaBriefRequest  # noqa: E402
from medgemma_pipeline.service import MedGemmaPipeline  # noqa: E402

MIN_NIGHTS = 14
MAX_NIGHTS = 28
BASELINE_NIGHTS = 14
CUSUM_THRESHOLD = 4.0
SEVERITY_P4 = "P4"
CODE_DRIFT = "NIGHTLY_RESTLESSNESS_P4_BRIEF"
CODE_STABLE = "NIGHTLY_RESTLESSNESS_STABLE"
REASON_NO_IMPORTANT_CHANGE = "no_important_change"


@dataclass(frozen=True)
class SavedNight:
    day: int
    restlessness: float
    temp_c: float = 28.0
    noise_db: float = 0.0
    med_change: bool = False
    flagged: bool = False


@dataclass
class NightlySummaryResult:
    patient_id: str
    severity: str
    code: str
    nights_used: int
    skipped_flagged: int
    cusum_value: float
    cusum_triggered: bool
    z_score: float
    suppressed: bool
    reason: str
    brief: dict[str, Any] | None = field(default=None)
    messages: dict[str, Any] | None = field(default=None)


def _covariates(night: SavedNight) -> dict[str, Any]:
    return {
        "hour": 0.0,
        "temp_c": night.temp_c,
        "noise_db": night.noise_db,
        "med_change": night.med_change,
    }


class NightlyRestlessnessSummary:
    """P4-only nightly restlessness summary over 14..28 saved nights.

    Starting values are fit on nights before day 14; flagged (acute P1/P2)
    episodes are skipped and mask the AR carry. h = 4.0. When nothing important
    changed the deterministic template is used; the brief always goes through
    MedGemmaPipeline and never produces an alert or medical advice.
    """

    def __init__(
        self,
        pipeline: MedGemmaPipeline | None = None,
        coordinator: P4MessageCoordinator | None = None,
    ) -> None:
        self.pipeline = pipeline or MedGemmaPipeline()
        self.template_pipeline = MedGemmaPipeline(client=None)
        self.coordinator = coordinator or P4MessageCoordinator()

    async def run(
        self,
        patient_id: str,
        nights: list[SavedNight],
        *,
        consent_status: str = "ACTIVE",
        locale: str = "bn",
        t_i95_minutes: float = 15.0,
        heat_tier: str = "NO_ADVISORY",
        correlation_id: str = "",
    ) -> NightlySummaryResult:
        ordered = sorted(nights, key=lambda item: item.day)[:MAX_NIGHTS]
        if len(ordered) < MIN_NIGHTS:
            raise ValueError(f"need at least {MIN_NIGHTS} saved nights, got {len(ordered)}")
        baseline = [
            night for night in ordered if night.day < BASELINE_NIGHTS and not night.flagged
        ]
        model = HierarchicalBayesianModel(
            cohort_prior_mean=np.zeros(6),
            cohort_prior_cov=np.eye(6) * 100.0,
            phi=0.3,
            residual_sigma=1.0,
        )
        if baseline:
            model.fit(
                [_covariates(night) for night in baseline],
                [night.restlessness for night in baseline],
            )
        cusum = NightlyCUSUM(threshold=CUSUM_THRESHOLD)
        prev_flagged = False
        last_z = 0.0
        skipped = 0
        for night in ordered:
            if night.day < BASELINE_NIGHTS:
                continue
            prediction = model.predict(
                night.restlessness, _covariates(night), prev_flagged=prev_flagged
            )
            prev_flagged = night.flagged
            if night.flagged:
                skipped += 1
                continue
            last_z = prediction.z
            cusum.update(prediction.z)

        triggered = cusum.triggered()
        if consent_status not in ("ACTIVE", "REVOKED", "PROFILING_OPT_OUT"):
            consent_status = "PROFILING_OPT_OUT"
        request = MedGemmaBriefRequest(
            z_score=last_z,
            cusum_value=cusum.value,
            t_i95_minutes=t_i95_minutes,
            heat_tier=heat_tier,  # type: ignore[arg-type]
            locale=locale,  # type: ignore[arg-type]
            consent_status=consent_status,  # type: ignore[arg-type]
            correlation_id=correlation_id or f"nightly:{patient_id}:{ordered[-1].day}",
        )
        pipeline = self.pipeline if triggered else self.template_pipeline
        outcome = await pipeline.run(request)
        reason_override = (
            "" if triggered or outcome.suppressed else REASON_NO_IMPORTANT_CHANGE
        )
        brief = outcome.response.model_dump() if outcome.response is not None else None
        messages: dict[str, Any] | None = None
        if not outcome.suppressed:
            messages = self._compose_messages(
                patient_id,
                ordered,
                triggered=triggered,
                locale=locale,
                heat_tier=heat_tier,
            )
        return NightlySummaryResult(
            patient_id=patient_id,
            severity=SEVERITY_P4,
            code=CODE_DRIFT if triggered else CODE_STABLE,
            nights_used=len(ordered),
            skipped_flagged=skipped,
            cusum_value=cusum.value,
            cusum_triggered=triggered,
            z_score=last_z,
            suppressed=outcome.suppressed,
            reason=reason_override or outcome.reason,
            brief=brief,
            messages=messages,
        )

    def _compose_messages(
        self,
        patient_id: str,
        ordered: list[SavedNight],
        *,
        triggered: bool,
        locale: str,
        heat_tier: str,
    ) -> dict[str, Any]:
        baseline = [
            night.restlessness
            for night in ordered
            if night.day < BASELINE_NIGHTS and not night.flagged
        ]
        recent = [
            night.restlessness
            for night in ordered
            if night.day >= BASELINE_NIGHTS and not night.flagged
        ]
        observations: tuple[DriftObservation, ...] = ()
        if triggered and baseline and recent:
            baseline_mean = sum(baseline) / len(baseline)
            current_mean = sum(recent) / len(recent)
            direction = "stable"
            if current_mean > baseline_mean * 1.05:
                direction = "up"
            elif current_mean < baseline_mean * 0.95:
                direction = "down"
            observations = (
                DriftObservation(
                    metric_key="restlessness_idx",
                    baseline_mean=baseline_mean,
                    current_mean=current_mean,
                    direction=direction,
                ),
            )
        bundle = self.coordinator.compose(
            severity=SEVERITY_P4,
            patient_id=patient_id,
            observations=observations,
            nudge_kind="CHECK_IN" if triggered else None,
            locale_hint=locale,
            hour_of_day=9,
            heat_tier=heat_tier,
        )
        return bundle.to_dict()


async def load_saved_nights(
    pool: Any, patient_id: str, max_nights: int = MAX_NIGHTS
) -> tuple[list[SavedNight], float]:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT date_trunc('day', epoch_ts) AS night,
                   AVG(restlessness) AS restlessness,
                   AVG(temp_c) AS temp_c,
                   MAX(t_i95_min) AS t_i95_min
            FROM telemetry_epochs
            WHERE patient_id = $1
            GROUP BY 1 ORDER BY 1 DESC LIMIT $2
            """,
            patient_id,
            max_nights,
        )
        flagged_rows = await conn.fetch(
            """
            SELECT DISTINCT date_trunc('day', created_at) AS night
            FROM safety_incidents
            WHERE patient_id = $1 AND severity IN ('P1', 'P2')
            """,
            patient_id,
        )
    flagged = {row["night"] for row in flagged_rows}
    ordered = sorted(rows, key=lambda row: row["night"])
    nights = [
        SavedNight(
            day=index + 1,
            restlessness=float(row["restlessness"]),
            temp_c=float(row["temp_c"]),
            flagged=row["night"] in flagged,
        )
        for index, row in enumerate(ordered)
    ]
    t_i95 = float(ordered[-1]["t_i95_min"]) if ordered else 15.0
    return nights, t_i95
