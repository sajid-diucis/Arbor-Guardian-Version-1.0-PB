"""Learning-loop tests on generated data: clock match, train, unseen-day gate,
drift watch, retrain, unknown, and the Wi-Fi advisory safety contract."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REF_DIR = ROOT / "firmware" / "esp32_s3" / "csi_fusion"
sys.path.insert(0, str(REF_DIR / "python_reference"))

from csi_fusion_ref import (  # noqa: E402
    EMBEDDING_DIM,
    MAX_WIFI_LABELS,
    WIFI_UNKNOWN_CONFIDENCE,
    WIFI_UNKNOWN_MARGIN,
    FusionOutput,
    FusionState,
)
from wifi_learning_loop import (  # noqa: E402
    ACCEPT_ACCURACY,
    DAY_MS,
    LABEL_INDEX,
    WIFI_LABELS,
    CsiFrame,
    LabeledSample,
    LabelEvent,
    LearningLoop,
    WifiLabel,
    fit,
    fuse,
    generate_dataset,
    match_clocks,
    split_by_day,
    train_model,
)


def _rotate(label: WifiLabel) -> WifiLabel:
    return WIFI_LABELS[(LABEL_INDEX[label] + 1) % len(WIFI_LABELS)]


def _relabel(samples: list[LabeledSample]) -> list[LabeledSample]:
    return [
        LabeledSample(
            embedding=sample.embedding,
            label=_rotate(sample.label),
            day=sample.day,
            timestamp_ms=sample.timestamp_ms,
            source=sample.source,
        )
        for sample in samples
    ]


def test_generated_data_is_deterministic() -> None:
    frames_a, events_a = generate_dataset(days=3, per_label=5, seed=11)
    frames_b, events_b = generate_dataset(days=3, per_label=5, seed=11)
    assert [f.embedding for f in frames_a] == [f.embedding for f in frames_b]
    assert [e.label for e in events_a] == [e.label for e in events_b]
    assert len(frames_a) == 3 * len(WIFI_LABELS) * 5


def test_clock_matching_recovers_labels_with_offset() -> None:
    frames, events = generate_dataset(days=2, per_label=4, seed=3)
    offset = 250
    shifted = [LabelEvent(e.label, e.timestamp_ms + offset, e.source) for e in events]
    matched = match_clocks(frames, shifted, clock_offset_ms=-offset)
    assert len(matched) == len(frames)
    assert all(sample.label == event.label for sample, event in zip(matched, events, strict=True))


def test_clock_mismatch_outside_tolerance_drops_labels() -> None:
    frame = CsiFrame(embedding=[0.0] * EMBEDDING_DIM, timestamp_ms=5000, day=0)
    event = LabelEvent(label=WifiLabel.STILL, timestamp_ms=6000, source="wristband")
    assert match_clocks([frame], [event], clock_offset_ms=-1000) != []
    assert match_clocks([frame], [event], clock_offset_ms=0) == []


def test_collect_preserves_label_source() -> None:
    frames, events = generate_dataset(days=1, per_label=2, seed=5)
    loop = LearningLoop()
    samples = loop.collect(frames, events)
    wristband = {s.label for s in samples if s.source == "wristband"}
    bed = {s.label for s in samples if s.source == "bed"}
    assert wristband == {WifiLabel.WALKING, WifiLabel.SITTING, WifiLabel.STANDING, WifiLabel.STILL}
    assert bed == {WifiLabel.IN_BED, WifiLabel.LEFT_BED, WifiLabel.RESTLESS}


def test_train_and_unseen_day_gate_accepts() -> None:
    frames, events = generate_dataset(days=6, per_label=20, seed=7)
    samples = match_clocks(frames, events)
    train, test = split_by_day(samples, test_days={4, 5})
    assert {s.day for s in test} == {4, 5}
    assert all(s.day not in {4, 5} for s in train)
    model, accuracy = fit(train, test)
    assert model is not None
    assert accuracy >= ACCEPT_ACCURACY
    assert accuracy == pytest.approx(1.0, abs=0.05)


def test_unseen_day_gate_rejects_failing_model() -> None:
    frames, events = generate_dataset(days=4, per_label=10, seed=9)
    samples = match_clocks(frames, events)
    train, test = split_by_day(samples, test_days={3})
    model, accuracy = fit(train, _relabel(test))
    assert model is None
    assert accuracy < ACCEPT_ACCURACY


def test_loop_adopts_only_passing_model() -> None:
    frames, events = generate_dataset(days=5, per_label=15, seed=13)
    samples = match_clocks(frames, events)
    train, test = split_by_day(samples, test_days={4})
    loop = LearningLoop()
    assert loop.fit(train, _relabel(test)) is False
    assert loop.model is None
    assert loop.predict(test[0].embedding) is None
    assert loop.fit(train, test) is True
    assert loop.model is not None
    prediction = loop.predict(test[0].embedding)
    assert prediction is not None and prediction[0] == test[0].label


def test_low_confidence_answers_unknown() -> None:
    frames, events = generate_dataset(days=3, per_label=10, seed=17)
    samples = match_clocks(frames, events)
    model = train_model(samples)
    assert model.predict([0.0] * EMBEDDING_DIM) is None
    far = [0.0] * EMBEDDING_DIM
    far[63] = 1.0
    assert model.predict(far) is None


def test_drift_watch_triggers_retrain() -> None:
    frames, events = generate_dataset(days=6, per_label=20, seed=21)
    samples = match_clocks(frames, events)
    train, test = split_by_day(samples, test_days={4, 5})
    loop = LearningLoop()
    assert loop.fit(train, test) is True
    assert loop.watch(test) is False
    assert loop.watch(_relabel(test)) is True
    assert loop.retrain(train, test) is True
    assert loop.retrain_count == 1
    assert loop.watch(test) is False


def test_wifi_never_cancels_delays_or_lowers_alert() -> None:
    bed_p1 = FusionOutput(state=FusionState.BED_EXIT_BATHROOM, trigger_p1=True)
    for label in WIFI_LABELS:
        for confidence in (0.9, 0.3):
            out = fuse(bed_p1, label, confidence, bed_present=False)
            assert out.trigger_p1 is True
            assert out.bed_state == FusionState.BED_EXIT_BATHROOM
    bed_p2 = FusionOutput(state=FusionState.BED_EXIT_BATHROOM, trigger_p2_check=True)
    out = fuse(bed_p2, WifiLabel.IN_BED, 0.95, bed_present=True)
    assert out.trigger_p2_check is True
    assert out.trigger_p1 is False


def test_wifi_may_start_extra_check_but_not_p1() -> None:
    calm = FusionOutput(state=FusionState.CALM_SLEEP)
    out = fuse(calm, WifiLabel.LEFT_BED, 0.95, bed_present=True)
    assert out.wifi_extra_check is True
    assert out.trigger_p2_check is True
    assert out.trigger_p1 is False


def test_disagreement_with_bed_sensor_requests_band_again() -> None:
    calm = FusionOutput(state=FusionState.CALM_SLEEP)
    in_bed_disagree = fuse(calm, WifiLabel.IN_BED, 0.95, bed_present=False)
    assert in_bed_disagree.request_band_recheck is True
    left_bed_disagree = fuse(calm, WifiLabel.LEFT_BED, 0.95, bed_present=True)
    assert left_bed_disagree.request_band_recheck is True
    agree = fuse(calm, WifiLabel.IN_BED, 0.95, bed_present=True)
    assert agree.request_band_recheck is False


def test_unknown_wifi_takes_no_action() -> None:
    calm = FusionOutput(state=FusionState.CALM_SLEEP)
    for label, confidence in ((None, 0.0), (WifiLabel.LEFT_BED, 0.3)):
        out = fuse(calm, label, confidence, bed_present=True)
        assert out.wifi_extra_check is False
        assert out.request_band_recheck is False
        assert out.trigger_p2_check is False
        assert out.trigger_p1 is False


def test_mirror_constants_match_cpp_config() -> None:
    config = (REF_DIR / "csi_config.h").read_text(encoding="utf-8")
    max_labels = re.search(r"MAX_WIFI_LABELS\s*=\s*(\d+)", config)
    confidence = re.search(r"WIFI_UNKNOWN_CONFIDENCE\s*=\s*([0-9.]+)f", config)
    margin = re.search(r"WIFI_UNKNOWN_MARGIN\s*=\s*([0-9.]+)f", config)
    assert max_labels is not None and int(max_labels.group(1)) == MAX_WIFI_LABELS
    assert confidence is not None
    assert float(confidence.group(1)) == pytest.approx(WIFI_UNKNOWN_CONFIDENCE)
    assert margin is not None
    assert float(margin.group(1)) == pytest.approx(WIFI_UNKNOWN_MARGIN)
    assert len(WIFI_LABELS) <= MAX_WIFI_LABELS


def test_untrained_loop_answers_unknown() -> None:
    loop = LearningLoop()
    assert loop.predict([0.0] * EMBEDDING_DIM) is None
    assert loop.watch([]) is True


def test_clock_offset_constant_sanity() -> None:
    assert DAY_MS == 86_400_000
    frame = CsiFrame(embedding=[0.0] * EMBEDDING_DIM, timestamp_ms=DAY_MS, day=1)
    event = LabelEvent(label=WifiLabel.STILL, timestamp_ms=DAY_MS, source="wristband")
    matched = match_clocks([frame], [event])
    assert len(matched) == 1 and matched[0].day == 1
