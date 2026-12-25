"""Deterministic Python reference for the ESP32-S3 CSI + Smart Pillow fusion engine.

Mirrors `sensor_fusion.h/.cpp` and `edge_adaptation.h/.cpp` 1:1 so GitHub Actions
can verify the truth table, EMA adaptation freeze, alpha clamping, authenticated
benign-cluster policy, safety floor, and factory rollback offline on x86_64.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

TX_RX_DISTANCE_METERS = 3.2
FIXED_WIFI_CHANNEL = 6
CSI_BEACON_RATE_HZ_MIN = 50.0
CSI_BEACON_RATE_HZ_MAX = 100.0
CSI_SUBCARRIER_COUNT = 64
CSI_HISTORY_FRAMES = 128
FSR_HISTORY_SAMPLES = 64
PIEZO_HISTORY_SAMPLES = 64

EMA_ALPHA_MIN = 0.01
EMA_ALPHA_MAX = 0.05
EMA_ALPHA_DEFAULT = 0.02
MAX_BENIGN_CLUSTERS = 32
MAX_WIFI_LABELS = 8
WIFI_UNKNOWN_CONFIDENCE = 0.5
WIFI_UNKNOWN_MARGIN = 0.05
STILLNESS_FALL_SEC = 10.0
CSI_WATCHDOG_TIMEOUT_MS = 1000

CORE0_WIFI = 0
CORE1_DSP = 1

CALM_PIEZO_ENERGY_MAX = 0.15
CALM_CSI_ENERGY_MAX = 0.20
CSI_LOW_FREQUENCY_MAX_HZ = 2.0
CSI_HIGH_NOISE_FREQUENCY_MIN_HZ = 20.0
RESTLESS_PIEZO_IRREGULARITY_MIN = 0.5
RESTLESS_CSI_IRREGULARITY_MIN = 0.5
FALL_SPIKE_CSI_ENERGY_MIN = 0.75

T95_DEFAULT_MINUTES = 15.0
T95_MIN_MINUTES = 8.0
T95_MAX_MINUTES = 120.0
P2_CHECK_BED_EXIT_MIN_MINUTES = 8.0
P2_CHECK_FACTOR = 0.75
P1_BED_EXIT_ADD_MINUTES = 5.0
P1_BED_EXIT_FLOOR_MINUTES = 18.0

EMBEDDING_DIM = 64


class FusionState(StrEnum):
    UNCALIBRATED = "UNCALIBRATED"
    CALM_SLEEP = "CALM_SLEEP"
    ENV_NOISE_FILTERED = "ENV_NOISE_FILTERED"
    BED_EXIT_BATHROOM = "BED_EXIT_BATHROOM"
    POTENTIAL_FALL = "POTENTIAL_FALL"
    RESTLESS_IN_BED = "RESTLESS_IN_BED"


class PrototypeKind(StrEnum):
    FAN_AMBIENT_NOISE = "fan_ambient_noise"
    CALM_BREATHING = "calm_breathing"
    NORMAL_GAIT = "normal_gait"


@dataclass
class SensorSample:
    bed_present: bool = False
    piezo_energy: float = 0.0
    piezo_irregularity: float = 0.0
    csi_energy: float = 0.0
    csi_irregularity: float = 0.0
    csi_dominant_frequency_hz: float = 0.0
    stillness_seconds: float = 0.0
    flatline_stillness: bool = False
    timestamp_ms: int = 0
    p2_check_unanswered: bool = False


@dataclass
class FusionOutput:
    state: FusionState = FusionState.UNCALIBRATED
    csi_alarm_suppressed: bool = False
    start_timer_bed_exit: bool = False
    trigger_p2_check: bool = False
    trigger_p1: bool = False
    restlessness_index: float = 0.0


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


def _minutes_elapsed(start_ms: int, now_ms: int) -> float:
    return (now_ms - start_ms) / 60000.0


class SensorFusionEngineRef:
    def __init__(self, t_i95_minutes: float = T95_DEFAULT_MINUTES) -> None:
        self.set_t_i95_minutes(t_i95_minutes)
        self.reset()

    def set_t_i95_minutes(self, value: float) -> None:
        self.t_i95_minutes = min(T95_MAX_MINUTES, max(T95_MIN_MINUTES, value))

    def reset(self) -> None:
        self.bed_present_prev = False
        self.bed_exit_start_ms = 0
        self.bed_exit_active = False
        self.bed_exit_p2_fired = False
        self.bed_exit_p1_fired = False

    def process(self, sample: SensorSample) -> FusionOutput:
        fall_condition = (
            not sample.bed_present
            and sample.csi_energy >= FALL_SPIKE_CSI_ENERGY_MIN
            and sample.flatline_stillness
            and sample.stillness_seconds >= STILLNESS_FALL_SEC
        )
        if fall_condition:
            output = FusionOutput(state=FusionState.POTENTIAL_FALL)
            output.trigger_p1 = sample.p2_check_unanswered
            output.trigger_p2_check = not sample.p2_check_unanswered
            return output

        if sample.bed_present != self.bed_present_prev:
            if self.bed_present_prev and not sample.bed_present:
                self.bed_exit_start_ms = sample.timestamp_ms
                self.bed_exit_active = True
                self.bed_exit_p2_fired = False
                self.bed_exit_p1_fired = False
            elif not self.bed_present_prev and sample.bed_present:
                self.bed_exit_p2_fired = False
                self.bed_exit_p1_fired = False
                self.bed_exit_start_ms = 0
                self.bed_exit_active = False
            self.bed_present_prev = sample.bed_present

        if not sample.bed_present and self.bed_exit_active:
            elapsed_min = _minutes_elapsed(self.bed_exit_start_ms, sample.timestamp_ms)
            p2_at_min = max(P2_CHECK_BED_EXIT_MIN_MINUTES, P2_CHECK_FACTOR * self.t_i95_minutes)
            p1_at_min = max(self.t_i95_minutes + P1_BED_EXIT_ADD_MINUTES, P1_BED_EXIT_FLOOR_MINUTES)
            output = FusionOutput(
                state=FusionState.BED_EXIT_BATHROOM, start_timer_bed_exit=True
            )
            if (
                elapsed_min >= p1_at_min
                and sample.p2_check_unanswered
                and not self.bed_exit_p1_fired
            ):
                output.trigger_p1 = True
                self.bed_exit_p1_fired = True
            elif elapsed_min >= p2_at_min and not self.bed_exit_p2_fired:
                output.trigger_p2_check = True
                self.bed_exit_p2_fired = True
            return output

        if sample.bed_present:
            calm_piezo = (
                sample.piezo_energy <= CALM_PIEZO_ENERGY_MAX
                and sample.piezo_irregularity < RESTLESS_PIEZO_IRREGULARITY_MIN
            )
            restless = (
                sample.piezo_irregularity >= RESTLESS_PIEZO_IRREGULARITY_MIN
                and sample.csi_irregularity >= RESTLESS_CSI_IRREGULARITY_MIN
            )
            if restless:
                output = FusionOutput(state=FusionState.RESTLESS_IN_BED)
                output.restlessness_index = _clamp01(
                    0.5 * sample.piezo_irregularity + 0.5 * sample.csi_irregularity
                )
                return output
            if (
                calm_piezo
                and sample.csi_dominant_frequency_hz <= CSI_LOW_FREQUENCY_MAX_HZ
                and sample.csi_energy <= CALM_CSI_ENERGY_MAX
            ):
                return FusionOutput(state=FusionState.CALM_SLEEP)
            return FusionOutput(
                state=FusionState.ENV_NOISE_FILTERED, csi_alarm_suppressed=True
            )

        high_steady_noise = sample.csi_dominant_frequency_hz >= CSI_HIGH_NOISE_FREQUENCY_MIN_HZ
        return FusionOutput(
            state=FusionState.ENV_NOISE_FILTERED, csi_alarm_suppressed=high_steady_noise
        )


def _l2_norm(vector: list[float]) -> float:
    return math.sqrt(sum(value * value for value in vector))


def _normalize(vector: list[float]) -> list[float]:
    norm = _l2_norm(vector)
    scale = 1.0 / norm if norm > 1e-6 else 1.0
    return [value * scale for value in vector]


def clamp_alpha(alpha: float) -> float:
    return min(EMA_ALPHA_MAX, max(EMA_ALPHA_MIN, alpha))


class EdgeAdaptationRef:
    def __init__(self) -> None:
        self.ema_alpha = EMA_ALPHA_DEFAULT
        self.episode_active = False
        self.centroids: dict[PrototypeKind, list[float]] = {}
        self.benign_clusters: list[list[float]] = []
        self.labeled_centroids: dict[int, list[float]] = {}

    def update_prototype(
        self, kind: PrototypeKind, embedding: list[float], alpha: float
    ) -> bool:
        if self.episode_active:
            return False
        if len(embedding) != EMBEDDING_DIM:
            return False
        clamped = clamp_alpha(alpha)
        self.ema_alpha = clamped
        unit = _normalize(embedding)
        centroid = self.centroids.get(kind)
        if centroid is None:
            self.centroids[kind] = list(unit)
            return True
        updated = [(1.0 - clamped) * v + clamped * u for v, u in zip(centroid, unit, strict=False)]
        self.centroids[kind] = _normalize(updated)
        return True

    def add_benign_cluster(self, embedding: list[float], verified_downlink_auth: bool) -> bool:
        if self.episode_active or not verified_downlink_auth:
            return False
        if len(embedding) != EMBEDDING_DIM:
            return False
        if len(self.benign_clusters) >= MAX_BENIGN_CLUSTERS:
            return False
        self.benign_clusters.append(_normalize(embedding))
        return True

    def update_labeled_prototype(self, label: int, embedding: list[float], alpha: float) -> bool:
        if self.episode_active or label < 0 or label >= MAX_WIFI_LABELS:
            return False
        if len(embedding) != EMBEDDING_DIM:
            return False
        clamped = clamp_alpha(alpha)
        self.ema_alpha = clamped
        unit = _normalize(embedding)
        centroid = self.labeled_centroids.get(label)
        if centroid is None:
            self.labeled_centroids[label] = list(unit)
            return True
        updated = [(1.0 - clamped) * v + clamped * u for v, u in zip(centroid, unit, strict=False)]
        self.labeled_centroids[label] = _normalize(updated)
        return True

    def predict_labeled(self, embedding: list[float]) -> tuple[int, float] | None:
        if len(embedding) != EMBEDDING_DIM:
            return None
        unit = _normalize(embedding)
        best_label = -1
        best_score = -2.0
        second_score = -2.0
        for label, centroid in self.labeled_centroids.items():
            score = sum(a * b for a, b in zip(unit, centroid, strict=False))
            if score > best_score:
                second_score = best_score
                best_score = score
                best_label = label
            elif score > second_score:
                second_score = score
        if best_label < 0:
            return None
        if best_score < WIFI_UNKNOWN_CONFIDENCE:
            return None
        if second_score > -1.0 and (best_score - second_score) < WIFI_UNKNOWN_MARGIN:
            return None
        return best_label, best_score

    def reset_labeled_prototypes(self) -> None:
        self.labeled_centroids = {}

    def labeled_prototype_count(self) -> int:
        return len(self.labeled_centroids)

    def factory_rollback(self) -> None:
        self.centroids = {}
        self.benign_clusters = []
        self.labeled_centroids = {}
        self.episode_active = False
        self.ema_alpha = EMA_ALPHA_DEFAULT
