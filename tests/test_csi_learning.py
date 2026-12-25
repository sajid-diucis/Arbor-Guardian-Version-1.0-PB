from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REF_DIR = ROOT / "firmware" / "esp32_s3" / "csi_fusion"
sys.path.insert(0, str(REF_DIR / "python_reference"))

from csi_fusion_ref import (  # noqa: E402
    EMBEDDING_DIM,
    FusionOutput,
    SensorFusionEngineRef,
    SensorSample,
)
from csi_learning_ref import (  # noqa: E402
    CLOCK_TOLERANCE_MS,
    DRIFT_MIN_SAMPLES,
    GATE_MIN_ACCURACY,
    MAX_SAMPLES_PER_CLASS,
    MIN_SAMPLES_PER_CLASS,
    UNKNOWN,
    ActivityLabel,
    CsiWindow,
    LabelSpan,
    LearningLoop,
    apply_wifi_assist,
    collect_samples,
    estimate_clock_offset_ms,
    train_model,
)

WRISTBAND_SHIFT_MS = 1200
BED_SHIFT_MS = -800
OFFSETS = {"wristband": -WRISTBAND_SHIFT_MS, "bed": -BED_SHIFT_MS}


def make_bases(seed: int = 20) -> dict[ActivityLabel, list[float]]:
    rng = random.Random(seed)  # noqa: S311 - synthetic data only, never security
    bases: dict[ActivityLabel, list[float]] = {}
    for label in ActivityLabel:
        vector = [rng.gauss(0.0, 1.0) for _ in range(EMBEDDING_DIM)]
        norm = sum(value * value for value in vector) ** 0.5
        bases[label] = [value / norm for value in vector]
    return bases


def make_day(
    bases: dict[ActivityLabel, list[float]],
    day: int,
    noise: float = 0.05,
    per_class: int = 12,
    seed: int = 100,
) -> tuple[list[CsiWindow], list[LabelSpan]]:
    rng = random.Random(seed + day)  # noqa: S311 - synthetic data only, never security
    windows: list[CsiWindow] = []
    spans: list[LabelSpan] = []
    wristband = {ActivityLabel.WALKING, ActivityLabel.SITTING, ActivityLabel.STANDING,
                 ActivityLabel.STILL}
    for index, label in enumerate(ActivityLabel):
        slot = index * 120_000
        source = "wristband" if label in wristband else "bed"
        shift = WRISTBAND_SHIFT_MS if source == "wristband" else BED_SHIFT_MS
        spans.append(LabelSpan(label, source, slot + shift, slot + 60_000 + shift))
        spacing = 50_000 // per_class
        for item in range(per_class):
            center = slot + 5_000 + item * spacing
            embedding = [value + rng.gauss(0.0, noise) for value in bases[label]]
            windows.append(CsiWindow(embedding, center, day))
    return windows, spans


def noisy_embedding(
    bases: dict[ActivityLabel, list[float]], label: ActivityLabel, seed: int, noise: float = 0.05
) -> list[float]:
    rng = random.Random(seed)  # noqa: S311 - synthetic data only, never security
    return [value + rng.gauss(0.0, noise) for value in bases[label]]


def test_clock_offset_estimation_uses_median() -> None:
    pairs = [(1000, 800), (2000, 1800), (5000, 100_000)]
    assert estimate_clock_offset_ms(pairs) == -200
    with pytest.raises(ValueError):
        estimate_clock_offset_ms([])


def test_clock_alignment_gates_collection() -> None:
    bases = make_bases()
    embedding = noisy_embedding(bases, ActivityLabel.WALKING, seed=1)
    span = LabelSpan(ActivityLabel.WALKING, "wristband", 10_000, 20_000)
    early = CsiWindow(embedding, 9_000, day=0)
    inside = CsiWindow(embedding, 9_500, day=0)
    aligned = collect_samples([early, inside], [span], {"wristband": -1200})
    assert [sample.label for sample in aligned] == [ActivityLabel.WALKING]
    assert collect_samples([inside], [span], {"wristband": 0}) == []
    assert collect_samples([inside], [span], {}) == []


def test_source_label_mismatch_rejected() -> None:
    bases = make_bases()
    embedding = noisy_embedding(bases, ActivityLabel.IN_BED, seed=2)
    window = CsiWindow(embedding, 15_000, day=0)
    wrong_wristband = LabelSpan(ActivityLabel.IN_BED, "wristband", 10_000, 20_000)
    wrong_bed = LabelSpan(ActivityLabel.WALKING, "bed", 10_000, 20_000)
    assert collect_samples([window], [wrong_wristband, wrong_bed], OFFSETS) == []


def test_ambiguous_and_boundary_windows_dropped() -> None:
    bases = make_bases()
    embedding = noisy_embedding(bases, ActivityLabel.WALKING, seed=3)
    spans = [
        LabelSpan(ActivityLabel.WALKING, "wristband", 10_000, 20_000),
        LabelSpan(ActivityLabel.STANDING, "wristband", 18_000, 30_000),
    ]
    ambiguous = CsiWindow(embedding, 19_000, day=0)
    boundary = CsiWindow(embedding, 10_000 + CLOCK_TOLERANCE_MS - 1, day=0)
    assert collect_samples([ambiguous, boundary], spans, {"wristband": 0}) == []


def test_unseen_day_gate_adopts_model() -> None:
    bases = make_bases()
    loop = LearningLoop()
    for day in range(5):
        windows, spans = make_day(bases, day)
        assert loop.ingest(day, windows, spans, OFFSETS) == 7 * 12
    assert loop.train_and_gate([0, 1, 2, 3], holdout_day=4) is True
    assert loop.last_report is not None
    assert loop.last_report.accuracy >= GATE_MIN_ACCURACY
    for index, label in enumerate(ActivityLabel):
        embedding = noisy_embedding(bases, label, seed=500 + index)
        prediction = loop.predict(embedding)
        assert prediction.label == label.value


def test_failed_gate_keeps_previous_model() -> None:
    bases = make_bases()
    loop = LearningLoop()
    for day in range(5):
        windows, spans = make_day(bases, day)
        loop.ingest(day, windows, spans, OFFSETS)
    assert loop.train_and_gate([0, 1, 2, 3], holdout_day=4) is True
    adopted = loop.active_model
    windows, spans = make_day(bases, day=5, noise=0.9)
    loop.ingest(5, windows, spans, OFFSETS)
    assert loop.train_and_gate([0, 1, 2, 3], holdout_day=5) is False
    assert loop.active_model is adopted


def test_holdout_day_must_be_unseen() -> None:
    loop = LearningLoop()
    with pytest.raises(ValueError):
        loop.train_and_gate([0, 1], holdout_day=1)


def test_low_confidence_answers_unknown() -> None:
    bases = make_bases()
    loop = LearningLoop()
    assert loop.predict(bases[ActivityLabel.WALKING]).label == UNKNOWN
    for day in range(5):
        windows, spans = make_day(bases, day)
        loop.ingest(day, windows, spans, OFFSETS)
    assert loop.train_and_gate([0, 1, 2, 3], holdout_day=4) is True
    rng = random.Random(9)  # noqa: S311 - synthetic data only, never security
    random_vector = [rng.gauss(0.0, 1.0) for _ in range(EMBEDDING_DIM)]
    assert loop.predict(random_vector).label == UNKNOWN
    assert loop.predict([1.0] * 8).label == UNKNOWN


def test_insufficient_samples_do_not_train() -> None:
    bases = make_bases()
    windows, spans = make_day(bases, day=0, per_class=MIN_SAMPLES_PER_CLASS - 1)
    samples = collect_samples(windows, spans, OFFSETS)
    assert train_model(samples) is None


def test_ingest_stays_bounded_per_class() -> None:
    bases = make_bases()
    loop = LearningLoop()
    windows, spans = make_day(bases, day=0, per_class=MAX_SAMPLES_PER_CLASS + 8)
    loop.ingest(0, windows, spans, OFFSETS)
    bucket = loop.days[0]
    for label in ActivityLabel:
        assert sum(1 for sample in bucket if sample.label == label) == MAX_SAMPLES_PER_CLASS


def test_drift_watch_triggers_retrain_on_generated_shift() -> None:
    bases = make_bases()
    loop = LearningLoop()
    for day in range(5):
        windows, spans = make_day(bases, day)
        loop.ingest(day, windows, spans, OFFSETS)
    assert loop.train_and_gate([0, 1, 2, 3], holdout_day=4) is True
    assert loop.needs_retrain() is False

    shifted = make_bases(seed=777)
    for index in range(DRIFT_MIN_SAMPLES + 6):
        label = list(ActivityLabel)[index % len(ActivityLabel)]
        loop.observe(noisy_embedding(shifted, label, seed=900 + index), label)
    assert loop.needs_retrain() is True

    for day in range(5, 10):
        windows, spans = make_day(shifted, day)
        loop.ingest(day, windows, spans, OFFSETS)
    assert loop.retrain([5, 6, 7, 8], holdout_day=9) is True
    assert loop.needs_retrain() is False
    for index, label in enumerate(ActivityLabel):
        prediction = loop.predict(noisy_embedding(shifted, label, seed=1200 + index))
        assert prediction.label == label.value


def make_fusion_outputs() -> list[tuple[bool, FusionOutput]]:
    engine = SensorFusionEngineRef()
    fall = engine.process(
        SensorSample(
            bed_present=False,
            csi_energy=0.9,
            flatline_stillness=True,
            stillness_seconds=12.0,
            p2_check_unanswered=True,
        )
    )
    engine = SensorFusionEngineRef()
    check = engine.process(
        SensorSample(
            bed_present=False,
            csi_energy=0.9,
            flatline_stillness=True,
            stillness_seconds=10.5,
        )
    )
    engine = SensorFusionEngineRef()
    engine.process(SensorSample(bed_present=True, timestamp_ms=0))
    timer = engine.process(SensorSample(bed_present=False, timestamp_ms=0))
    engine = SensorFusionEngineRef()
    calm = engine.process(SensorSample(bed_present=True, piezo_energy=0.05, csi_energy=0.1))
    return [(False, fall), (False, check), (False, timer), (True, calm)]


def test_wifi_never_cancels_delays_or_lowers_alerts() -> None:
    labels = [label.value for label in ActivityLabel] + [UNKNOWN, "not-a-label"]
    for bed_present, fusion in make_fusion_outputs():
        before = (
            fusion.state,
            fusion.trigger_p1,
            fusion.trigger_p2_check,
            fusion.start_timer_bed_exit,
            fusion.csi_alarm_suppressed,
            fusion.restlessness_index,
        )
        for label in labels:
            assist = apply_wifi_assist(fusion, label, bed_present)
            assert assist.fusion is fusion
            after = (
                assist.fusion.state,
                assist.fusion.trigger_p1,
                assist.fusion.trigger_p2_check,
                assist.fusion.start_timer_bed_exit,
                assist.fusion.csi_alarm_suppressed,
                assist.fusion.restlessness_index,
            )
            assert after == before


def test_disagreement_requests_band_again_and_extra_check() -> None:
    _, fusion = make_fusion_outputs()[3]
    disagree = apply_wifi_assist(fusion, ActivityLabel.WALKING.value, bed_present=True)
    assert disagree.request_band_recheck is True
    assert disagree.trigger_extra_check is True
    agree = apply_wifi_assist(fusion, ActivityLabel.IN_BED.value, bed_present=True)
    assert agree.request_band_recheck is False
    assert agree.trigger_extra_check is False
    absent_disagree = apply_wifi_assist(fusion, ActivityLabel.IN_BED.value, bed_present=False)
    assert absent_disagree.request_band_recheck is True
    absent_agree = apply_wifi_assist(fusion, ActivityLabel.WALKING.value, bed_present=False)
    assert absent_agree.request_band_recheck is False
    unknown = apply_wifi_assist(fusion, UNKNOWN, bed_present=True)
    assert unknown.request_band_recheck is False
    assert unknown.trigger_extra_check is False


def test_zero_llm_imports_in_learning_reference() -> None:
    text = (REF_DIR / "python_reference" / "csi_learning_ref.py").read_text(
        encoding="utf-8"
    ).lower()
    for token in ("langgraph", "vllm", "openai", "transformers", "medgemma", "llama"):
        assert token not in text, f"forbidden import token {token!r} found in reference"


def test_cpp_learner_constants_match_reference() -> None:
    text = (REF_DIR / "edge_adaptation.h").read_text(encoding="utf-8")
    for token in (
        "kMaxSamplesPerClass = 32",
        "kMinSamplesPerClass = 8",
        "kClockToleranceMs = 250",
        "kMinTopSimilarity = 0.55f",
        "kMinConfidenceMargin = 0.10f",
        "kDriftWindow = 64",
        "kDriftMinSamples = 24",
        "kDriftMinAccuracy = 0.70f",
    ):
        assert token in text, f"C++ learner constant {token!r} missing or drifted"
