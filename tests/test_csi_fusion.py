from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REF_DIR = ROOT / "firmware" / "esp32_s3" / "csi_fusion"
sys.path.insert(0, str(REF_DIR / "python_reference"))

from csi_fusion_ref import (  # noqa: E402
    EMA_ALPHA_DEFAULT,
    MAX_BENIGN_CLUSTERS,
    EdgeAdaptationRef,
    PrototypeKind,
    SensorFusionEngineRef,
    SensorSample,
    clamp_alpha,
)


def make_sample(**overrides: object) -> SensorSample:
    defaults: dict[str, object] = {
        "bed_present": True,
        "piezo_energy": 0.05,
        "piezo_irregularity": 0.05,
        "csi_energy": 0.1,
        "csi_irregularity": 0.05,
        "csi_dominant_frequency_hz": 1.0,
        "stillness_seconds": 0.0,
        "flatline_stillness": False,
        "timestamp_ms": 0,
        "p2_check_unanswered": False,
    }
    defaults.update(overrides)
    return SensorSample(**defaults)


def test_calm_sleep_state() -> None:
    engine = SensorFusionEngineRef()
    out = engine.process(make_sample())
    assert out.state.value == "CALM_SLEEP"
    assert not out.csi_alarm_suppressed


def test_env_noise_filtered_suppresses_fan() -> None:
    engine = SensorFusionEngineRef()
    in_bed = engine.process(make_sample(bed_present=True, csi_dominant_frequency_hz=25.0))
    assert in_bed.state.value == "ENV_NOISE_FILTERED"
    assert in_bed.csi_alarm_suppressed is True

    engine = SensorFusionEngineRef()
    empty_bed = engine.process(
        make_sample(bed_present=False, csi_dominant_frequency_hz=25.0, csi_energy=0.2)
    )
    assert empty_bed.state.value == "ENV_NOISE_FILTERED"
    assert empty_bed.csi_alarm_suppressed is True


def test_restless_in_bed_state() -> None:
    engine = SensorFusionEngineRef()
    out = engine.process(
        make_sample(bed_present=True, piezo_irregularity=0.8, csi_irregularity=0.9)
    )
    assert out.state.value == "RESTLESS_IN_BED"
    assert out.restlessness_index == pytest.approx(0.85)


def test_bed_exit_bathroom_timer_sequence() -> None:
    engine = SensorFusionEngineRef(t_i95_minutes=15.0)
    engine.process(make_sample(bed_present=True, timestamp_ms=0))

    exit_sample = engine.process(make_sample(bed_present=False, timestamp_ms=0))
    assert exit_sample.state.value == "BED_EXIT_BATHROOM"
    assert exit_sample.start_timer_bed_exit is True
    assert exit_sample.trigger_p2_check is False
    assert exit_sample.trigger_p1 is False

    p2 = engine.process(make_sample(bed_present=False, timestamp_ms=675_000))
    assert p2.state.value == "BED_EXIT_BATHROOM"
    assert p2.trigger_p2_check is True
    assert p2.trigger_p1 is False

    p1 = engine.process(
        make_sample(bed_present=False, timestamp_ms=1_201_000, p2_check_unanswered=True)
    )
    assert p1.state.value == "BED_EXIT_BATHROOM"
    assert p1.trigger_p1 is True


def test_potential_fall_escalation() -> None:
    engine = SensorFusionEngineRef()
    fall = dict(bed_present=False)
    p2 = engine.process(
        make_sample(
            csi_energy=0.9, flatline_stillness=True, stillness_seconds=10.5, **fall
        )
    )
    assert p2.state.value == "POTENTIAL_FALL"
    assert p2.trigger_p2_check is True
    assert p2.trigger_p1 is False

    p1 = engine.process(
        make_sample(
            csi_energy=0.9,
            flatline_stillness=True,
            stillness_seconds=12.0,
            p2_check_unanswered=True,
            **fall,
        )
    )
    assert p1.state.value == "POTENTIAL_FALL"
    assert p1.trigger_p1 is True


def test_adaptation_freeze_during_crisis() -> None:
    edge = EdgeAdaptationRef()
    first = [1.0 if index % 8 == 0 else 0.0 for index in range(64)]
    assert edge.update_prototype(PrototypeKind.CALM_BREATHING, first, 0.02)
    before = list(edge.centroids[PrototypeKind.CALM_BREATHING])
    edge.episode_active = True
    second = [1.0 if index % 4 == 0 else 0.0 for index in range(64)]
    assert edge.update_prototype(PrototypeKind.CALM_BREATHING, second, 0.03) is False
    assert edge.centroids[PrototypeKind.CALM_BREATHING] == before


def test_alpha_hard_clamping() -> None:
    assert clamp_alpha(0.5) == 0.05
    assert clamp_alpha(-0.1) == 0.01
    assert clamp_alpha(0.02) == 0.02

    edge = EdgeAdaptationRef()
    embedding = [float(index % 3) for index in range(64)]
    edge.update_prototype(PrototypeKind.NORMAL_GAIT, embedding, 0.5)
    assert edge.ema_alpha == 0.05
    edge.update_prototype(PrototypeKind.NORMAL_GAIT, embedding, -0.1)
    assert edge.ema_alpha == 0.01


def test_unauthenticated_feedback_rejected() -> None:
    edge = EdgeAdaptationRef()
    embedding = [1.0 if index % 5 == 0 else 0.0 for index in range(64)]
    assert edge.add_benign_cluster(embedding, False) is False
    assert edge.benign_clusters == []
    assert edge.add_benign_cluster(embedding, True) is True
    assert len(edge.benign_clusters) == 1


def test_minimum_variance_safety_floor_at_capacity() -> None:
    edge = EdgeAdaptationRef()
    for _index in range(MAX_BENIGN_CLUSTERS):
        embedding = [1.0 if position % 7 == 0 else 0.0 for position in range(64)]
        assert edge.add_benign_cluster(embedding, True) is True
    assert len(edge.benign_clusters) == MAX_BENIGN_CLUSTERS
    assert edge.add_benign_cluster([0.0] * 64, True) is False

    engine = SensorFusionEngineRef()
    out = engine.process(
        make_sample(
            bed_present=False,
            csi_energy=0.9,
            flatline_stillness=True,
            stillness_seconds=11.0,
        )
    )
    assert out.state.value == "POTENTIAL_FALL"
    assert out.trigger_p2_check is True


def test_factory_rollback_clears_mutable_prototypes() -> None:
    edge = EdgeAdaptationRef()
    embedding = [1.0 if index % 6 == 0 else 0.0 for index in range(64)]
    edge.update_prototype(PrototypeKind.FAN_AMBIENT_NOISE, embedding, 0.03)
    edge.add_benign_cluster(embedding, True)
    edge.episode_active = True
    edge.factory_rollback()
    assert edge.centroids == {}
    assert edge.benign_clusters == []
    assert edge.episode_active is False
    assert edge.ema_alpha == EMA_ALPHA_DEFAULT


def test_zero_llm_imports_in_reference() -> None:
    text = (REF_DIR / "python_reference" / "csi_fusion_ref.py").read_text(encoding="utf-8").lower()
    forbidden = (
        "langgraph",
        "vllm",
        "openai",
        "transformers",
        "medgemma",
        "llama",
        "groq",
        "anthropic",
    )
    for token in forbidden:
        assert token not in text, f"forbidden import token {token!r} found in reference"


def test_zero_dynamic_allocation_in_cpp() -> None:
    allocation_re = re.compile(
        r"\b(malloc|calloc|realloc|free)\s*\(|\bnew\b|\bdelete\b"
    )
    for path in REF_DIR.rglob("*"):
        if path.suffix not in {".h", ".cpp"}:
            continue
        text = path.read_text(encoding="utf-8")
        matches = allocation_re.findall(text)
        assert not matches, f"{path.name} contains dynamic allocation token {matches}"
