"""Wi-Fi learning loop built on the CSI fusion edge-adaptation reference.

Wristband labels (walking, sitting, standing, still) and bed labels (in bed, left
bed, restless) are matched to CSI frames by clock, collected, and used to train a
bounded labeled-prototype Wi-Fi model (the Python mirror of ``edge_adaptation.cpp``).
The loop trains, tests on unseen days, and only adopts a model that passes the
accuracy gate; it watches for drift and retrains. Low confidence answers "unknown".

Safety contract: Wi-Fi is advisory. It may start an extra check, but it never
cancels, delays, or lowers a bed-sensor alert. When Wi-Fi disagrees with the bed
sensor about presence, the loop asks for the wristband again.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from csi_fusion_ref import (
    EMBEDDING_DIM,
    EMA_ALPHA_DEFAULT,
    WIFI_UNKNOWN_CONFIDENCE,
    EdgeAdaptationRef,
    FusionOutput,
    FusionState,
)

CLOCK_TOLERANCE_MS = 500
ACCEPT_ACCURACY = 0.90
DRIFT_ACCURACY = 0.80
DAY_MS = 86_400_000


class WifiLabel(StrEnum):
    WALKING = "walking"
    SITTING = "sitting"
    STANDING = "standing"
    STILL = "still"
    IN_BED = "in_bed"
    LEFT_BED = "left_bed"
    RESTLESS = "restless"


WIFI_LABELS: tuple[WifiLabel, ...] = (
    WifiLabel.WALKING,
    WifiLabel.SITTING,
    WifiLabel.STANDING,
    WifiLabel.STILL,
    WifiLabel.IN_BED,
    WifiLabel.LEFT_BED,
    WifiLabel.RESTLESS,
)
LABEL_INDEX: dict[WifiLabel, int] = {label: index for index, label in enumerate(WIFI_LABELS)}
WRISTBAND_LABELS = frozenset(
    {WifiLabel.WALKING, WifiLabel.SITTING, WifiLabel.STANDING, WifiLabel.STILL}
)


@dataclass
class CsiFrame:
    embedding: list[float]
    timestamp_ms: int
    day: int


@dataclass
class LabelEvent:
    label: WifiLabel
    timestamp_ms: int
    source: str


@dataclass
class LabeledSample:
    embedding: list[float]
    label: WifiLabel
    day: int
    timestamp_ms: int
    source: str


class _Rng:
    """Deterministic linear-congruential generator (no crypto, no global state)."""

    def __init__(self, seed: int) -> None:
        self._state = seed & 0x7FFFFFFF

    def next_u32(self) -> int:
        self._state = (1103515245 * self._state + 12345) & 0x7FFFFFFF
        return self._state

    def uniform(self, low: float, high: float) -> float:
        return low + (high - low) * (self.next_u32() / 0x7FFFFFFF)


def _l2_norm(vector: list[float]) -> float:
    return math.sqrt(sum(value * value for value in vector))


def _normalize(vector: list[float]) -> list[float]:
    norm = _l2_norm(vector)
    scale = 1.0 / norm if norm > 1e-6 else 1.0
    return [value * scale for value in vector]


def _label_embedding(label_index: int, rng: _Rng) -> list[float]:
    embedding = [rng.uniform(-0.02, 0.02) for _ in range(EMBEDDING_DIM)]
    embedding[label_index * 8 + 4] += 1.0
    return embedding


def generate_dataset(
    days: int, per_label: int, seed: int = 7
) -> tuple[list[CsiFrame], list[LabelEvent]]:
    """Synthetic CSI frames plus clock-aligned wristband/bed label events."""
    rng = _Rng(seed)
    frames: list[CsiFrame] = []
    events: list[LabelEvent] = []
    for day in range(days):
        for label_index, label in enumerate(WIFI_LABELS):
            source = "wristband" if label in WRISTBAND_LABELS else "bed"
            for sample in range(per_label):
                timestamp = day * DAY_MS + label_index * 1_000_000 + sample * 1000
                frames.append(
                    CsiFrame(
                        embedding=_label_embedding(label_index, rng),
                        timestamp_ms=timestamp,
                        day=day,
                    )
                )
                events.append(LabelEvent(label=label, timestamp_ms=timestamp, source=source))
    return frames, events


def match_clocks(
    frames: list[CsiFrame],
    events: list[LabelEvent],
    tolerance_ms: int = CLOCK_TOLERANCE_MS,
    clock_offset_ms: int = 0,
) -> list[LabeledSample]:
    """Align each CSI frame to the nearest label event within tolerance."""
    samples: list[LabeledSample] = []
    for frame in frames:
        best: LabelEvent | None = None
        best_delta = tolerance_ms + 1
        for event in events:
            delta = abs(frame.timestamp_ms - (event.timestamp_ms + clock_offset_ms))
            if delta <= tolerance_ms and delta < best_delta:
                best_delta = delta
                best = event
        if best is not None:
            samples.append(
                LabeledSample(
                    embedding=frame.embedding,
                    label=best.label,
                    day=frame.day,
                    timestamp_ms=frame.timestamp_ms,
                    source=best.source,
                )
            )
    return samples


def _mean_unit(embeddings: list[list[float]]) -> list[float]:
    units = [_normalize(embedding) for embedding in embeddings]
    mean = [
        sum(unit[index] for unit in units) / len(units) for index in range(EMBEDDING_DIM)
    ]
    return _normalize(mean)


class WifiModel:
    """Labeled-prototype Wi-Fi classifier mirroring edge_adaptation.cpp."""

    def __init__(self) -> None:
        self.edge = EdgeAdaptationRef()

    def predict(self, embedding: list[float]) -> tuple[WifiLabel, float] | None:
        result = self.edge.predict_labeled(embedding)
        if result is None:
            return None
        index, confidence = result
        return WIFI_LABELS[index], confidence

    def accuracy(self, samples: list[LabeledSample]) -> float:
        if not samples:
            return 0.0
        correct = 0
        for sample in samples:
            prediction = self.predict(sample.embedding)
            if prediction is not None and prediction[0] == sample.label:
                correct += 1
        return correct / len(samples)


def train_model(samples: list[LabeledSample]) -> WifiModel:
    model = WifiModel()
    groups: dict[int, list[list[float]]] = {}
    for sample in samples:
        groups.setdefault(LABEL_INDEX[sample.label], []).append(sample.embedding)
    for index, embeddings in groups.items():
        model.edge.update_labeled_prototype(index, _mean_unit(embeddings), EMA_ALPHA_DEFAULT)
    return model


def fit(
    train_samples: list[LabeledSample],
    test_samples: list[LabeledSample],
    accept_accuracy: float = ACCEPT_ACCURACY,
) -> tuple[WifiModel | None, float]:
    """Train, then test on unseen days; adopt the model only if it passes the gate."""
    model = train_model(train_samples)
    accuracy = model.accuracy(test_samples)
    if accuracy >= accept_accuracy:
        return model, accuracy
    return None, accuracy


def split_by_day(
    samples: list[LabeledSample], test_days: set[int]
) -> tuple[list[LabeledSample], list[LabeledSample]]:
    train = [sample for sample in samples if sample.day not in test_days]
    test = [sample for sample in samples if sample.day in test_days]
    return train, test


class LearningLoop:
    """Collect -> train -> unseen-day gate -> watch -> retrain."""

    def __init__(
        self,
        accept_accuracy: float = ACCEPT_ACCURACY,
        drift_accuracy: float = DRIFT_ACCURACY,
    ) -> None:
        self.accept_accuracy = accept_accuracy
        self.drift_accuracy = drift_accuracy
        self.model: WifiModel | None = None
        self.last_accuracy = 0.0
        self.retrain_count = 0

    def collect(
        self,
        frames: list[CsiFrame],
        events: list[LabelEvent],
        clock_offset_ms: int = 0,
    ) -> list[LabeledSample]:
        return match_clocks(frames, events, clock_offset_ms=clock_offset_ms)

    def fit(self, train_samples: list[LabeledSample], test_samples: list[LabeledSample]) -> bool:
        model, accuracy = fit(train_samples, test_samples, self.accept_accuracy)
        self.last_accuracy = accuracy
        if model is None:
            return False
        self.model = model
        return True

    def predict(self, embedding: list[float]) -> tuple[WifiLabel, float] | None:
        if self.model is None:
            return None
        return self.model.predict(embedding)

    def watch(self, new_samples: list[LabeledSample]) -> bool:
        """Return True when accuracy drifts below the floor and a retrain is needed."""
        if self.model is None:
            return True
        accuracy = self.model.accuracy(new_samples)
        self.last_accuracy = accuracy
        return accuracy < self.drift_accuracy

    def retrain(
        self, train_samples: list[LabeledSample], test_samples: list[LabeledSample]
    ) -> bool:
        adopted = self.fit(train_samples, test_samples)
        if adopted:
            self.retrain_count += 1
        return adopted


@dataclass
class WifiAssistOutput:
    bed_state: FusionState = FusionState.UNCALIBRATED
    trigger_p1: bool = False
    trigger_p2_check: bool = False
    wifi_extra_check: bool = False
    request_band_recheck: bool = False
    wifi_label: WifiLabel | None = None
    wifi_confidence: float = 0.0


def fuse(
    bed_output: FusionOutput,
    wifi_label: WifiLabel | None,
    wifi_confidence: float,
    bed_present: bool,
) -> WifiAssistOutput:
    """Wi-Fi may add an extra check; it never cancels, delays, or lowers an alert."""
    trigger_p1 = bed_output.trigger_p1
    trigger_p2_check = bed_output.trigger_p2_check
    wifi_extra_check = False
    request_band_recheck = False

    if wifi_label is not None and wifi_confidence >= WIFI_UNKNOWN_CONFIDENCE:
        wifi_bed_claim: bool | None
        if wifi_label in (WifiLabel.IN_BED, WifiLabel.RESTLESS):
            wifi_bed_claim = True
        elif wifi_label == WifiLabel.LEFT_BED:
            wifi_bed_claim = False
        else:
            wifi_bed_claim = None
        if wifi_bed_claim is not None and wifi_bed_claim != bed_present:
            request_band_recheck = True
        if wifi_label in (WifiLabel.LEFT_BED, WifiLabel.RESTLESS) and not trigger_p2_check:
            wifi_extra_check = True
            trigger_p2_check = True

    return WifiAssistOutput(
        bed_state=bed_output.state,
        trigger_p1=trigger_p1,
        trigger_p2_check=trigger_p2_check,
        wifi_extra_check=wifi_extra_check,
        request_band_recheck=request_band_recheck,
        wifi_label=wifi_label,
        wifi_confidence=wifi_confidence,
    )
