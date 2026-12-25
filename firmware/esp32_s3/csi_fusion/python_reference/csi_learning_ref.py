"""Supervised Wi-Fi (CSI) learning-loop reference.

Mirrors `WifiLabelLearner` in `edge_adaptation.h/.cpp`: clock-aligned label
collection from the wristband (walking/sitting/standing/still) and the bed
sensor (in_bed/left_bed/restless), centroid training, an unseen-day adoption
gate, drift watch, and retraining. Low-confidence answers are "unknown".

Safety invariant: the fusion assist may only ADD an extra check or a band
re-query. It never cancels, delays, or lowers a P1/P2 alert, timer, or state
produced by `SensorFusionEngineRef`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from csi_fusion_ref import EMBEDDING_DIM, FusionOutput, _normalize

UNKNOWN = "unknown"

CLOCK_TOLERANCE_MS = 250
MAX_SAMPLES_PER_CLASS = 32
MIN_SAMPLES_PER_CLASS = 8
MIN_TOP_SIMILARITY = 0.55
MIN_CONFIDENCE_MARGIN = 0.10
GATE_MIN_ACCURACY = 0.85
GATE_MIN_CLASS_RECALL = 0.60
DRIFT_WINDOW = 64
DRIFT_MIN_SAMPLES = 24
DRIFT_MIN_ACCURACY = 0.70


class ActivityLabel(StrEnum):
    WALKING = "walking"
    SITTING = "sitting"
    STANDING = "standing"
    STILL = "still"
    IN_BED = "in_bed"
    LEFT_BED = "left_bed"
    RESTLESS = "restless"


WRISTBAND_LABELS = frozenset(
    (ActivityLabel.WALKING, ActivityLabel.SITTING, ActivityLabel.STANDING, ActivityLabel.STILL)
)
BED_LABELS = frozenset(
    (ActivityLabel.IN_BED, ActivityLabel.LEFT_BED, ActivityLabel.RESTLESS)
)

_BED_PRESENT_COMPATIBLE = frozenset(
    (ActivityLabel.IN_BED, ActivityLabel.RESTLESS, ActivityLabel.STILL, ActivityLabel.SITTING)
)
_BED_ABSENT_COMPATIBLE = frozenset(
    (
        ActivityLabel.WALKING,
        ActivityLabel.STANDING,
        ActivityLabel.LEFT_BED,
        ActivityLabel.SITTING,
        ActivityLabel.STILL,
    )
)


def estimate_clock_offset_ms(sync_pairs: list[tuple[int, int]]) -> int:
    """Median edge-minus-source offset from paired (source_ts, edge_ts) beacons."""
    if not sync_pairs:
        raise ValueError("at least one sync pair is required")
    diffs = sorted(edge_ms - source_ms for source_ms, edge_ms in sync_pairs)
    return diffs[len(diffs) // 2]


@dataclass
class LabelSpan:
    label: ActivityLabel
    source: str
    start_ms: int
    end_ms: int


@dataclass
class CsiWindow:
    embedding: list[float]
    center_ms: int
    day: int


@dataclass
class LabeledSample:
    label: ActivityLabel
    embedding: list[float]
    day: int


@dataclass
class Prediction:
    label: str
    similarity: float
    margin: float


def collect_samples(
    windows: list[CsiWindow],
    spans: list[LabelSpan],
    offsets_ms: dict[str, int],
    tolerance_ms: int = CLOCK_TOLERANCE_MS,
) -> list[LabeledSample]:
    aligned: list[tuple[int, int, ActivityLabel]] = []
    for span in spans:
        if span.source == "wristband" and span.label not in WRISTBAND_LABELS:
            continue
        if span.source == "bed" and span.label not in BED_LABELS:
            continue
        offset = offsets_ms.get(span.source)
        if offset is None:
            continue
        start = span.start_ms + offset + tolerance_ms
        end = span.end_ms + offset - tolerance_ms
        if end >= start:
            aligned.append((start, end, span.label))

    samples: list[LabeledSample] = []
    for window in windows:
        if len(window.embedding) != EMBEDDING_DIM:
            continue
        matches = [
            label for start, end, label in aligned if start <= window.center_ms <= end
        ]
        if len(matches) != 1:
            continue
        samples.append(
            LabeledSample(matches[0], _normalize(window.embedding), window.day)
        )
    return samples


class CentroidModel:
    def __init__(self, centroids: dict[ActivityLabel, list[float]]) -> None:
        self.centroids = centroids

    def predict(self, embedding: list[float]) -> Prediction:
        if not self.centroids or len(embedding) != EMBEDDING_DIM:
            return Prediction(UNKNOWN, 0.0, 0.0)
        unit = _normalize(embedding)
        scored = sorted(
            (
                (sum(a * b for a, b in zip(unit, centroid, strict=True)), label)
                for label, centroid in self.centroids.items()
            ),
            reverse=True,
        )
        top_similarity, top_label = scored[0]
        runner_up = scored[1][0] if len(scored) > 1 else -1.0
        margin = top_similarity - runner_up
        if top_similarity < MIN_TOP_SIMILARITY or margin < MIN_CONFIDENCE_MARGIN:
            return Prediction(UNKNOWN, top_similarity, margin)
        return Prediction(top_label.value, top_similarity, margin)


def train_model(samples: list[LabeledSample]) -> CentroidModel | None:
    grouped: dict[ActivityLabel, list[list[float]]] = {}
    for sample in samples:
        grouped.setdefault(sample.label, []).append(_normalize(sample.embedding))
    centroids: dict[ActivityLabel, list[float]] = {}
    for label, embeddings in grouped.items():
        if len(embeddings) < MIN_SAMPLES_PER_CLASS:
            continue
        mean = [sum(values) / len(values) for values in zip(*embeddings, strict=True)]
        centroids[label] = _normalize(mean)
    if not centroids:
        return None
    return CentroidModel(centroids)


@dataclass
class EvalReport:
    total: int
    correct: int
    unknown: int
    per_class_recall: dict[str, float]

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0


def evaluate_model(model: CentroidModel, samples: list[LabeledSample]) -> EvalReport:
    per_class_total: dict[str, int] = {}
    per_class_correct: dict[str, int] = {}
    correct = 0
    unknown = 0
    for sample in samples:
        prediction = model.predict(sample.embedding)
        key = sample.label.value
        per_class_total[key] = per_class_total.get(key, 0) + 1
        if prediction.label == key:
            correct += 1
            per_class_correct[key] = per_class_correct.get(key, 0) + 1
        elif prediction.label == UNKNOWN:
            unknown += 1
    recall = {
        label: per_class_correct.get(label, 0) / total
        for label, total in sorted(per_class_total.items())
    }
    return EvalReport(len(samples), correct, unknown, recall)


def passes_gate(report: EvalReport) -> bool:
    if report.total == 0:
        return False
    if report.accuracy < GATE_MIN_ACCURACY:
        return False
    return all(value >= GATE_MIN_CLASS_RECALL for value in report.per_class_recall.values())


class LearningLoop:
    def __init__(self) -> None:
        self.active_model: CentroidModel | None = None
        self.days: dict[int, list[LabeledSample]] = {}
        self.last_report: EvalReport | None = None
        self._drift: list[bool] = []

    def ingest(
        self,
        day: int,
        windows: list[CsiWindow],
        spans: list[LabelSpan],
        offsets_ms: dict[str, int],
    ) -> int:
        samples = collect_samples(windows, spans, offsets_ms)
        bucket = self.days.setdefault(day, [])
        for sample in samples:
            same_class = [
                index for index, item in enumerate(bucket) if item.label == sample.label
            ]
            if len(same_class) >= MAX_SAMPLES_PER_CLASS:
                bucket.pop(same_class[0])
            bucket.append(sample)
        return len(samples)

    def train_and_gate(self, train_days: list[int], holdout_day: int) -> bool:
        if holdout_day in train_days:
            raise ValueError("holdout day must be unseen during training")
        train_samples = [
            sample for day in sorted(train_days) for sample in self.days.get(day, [])
        ]
        candidate = train_model(train_samples)
        if candidate is None:
            self.last_report = None
            return False
        report = evaluate_model(candidate, self.days.get(holdout_day, []))
        self.last_report = report
        if passes_gate(report):
            self.active_model = candidate
            self._drift.clear()
            return True
        return False

    def retrain(self, train_days: list[int], holdout_day: int) -> bool:
        return self.train_and_gate(train_days, holdout_day)

    def predict(self, embedding: list[float]) -> Prediction:
        if self.active_model is None:
            return Prediction(UNKNOWN, 0.0, 0.0)
        return self.active_model.predict(embedding)

    def observe(self, embedding: list[float], truth: ActivityLabel) -> Prediction:
        prediction = self.predict(embedding)
        self._drift.append(prediction.label == truth.value)
        if len(self._drift) > DRIFT_WINDOW:
            self._drift.pop(0)
        return prediction

    def needs_retrain(self) -> bool:
        if len(self._drift) < DRIFT_MIN_SAMPLES:
            return False
        return sum(self._drift) / len(self._drift) < DRIFT_MIN_ACCURACY


@dataclass
class FusionAssist:
    fusion: FusionOutput
    trigger_extra_check: bool = False
    request_band_recheck: bool = False


def apply_wifi_assist(
    fusion: FusionOutput, wifi_label: str, bed_present: bool
) -> FusionAssist:
    # Safety invariant: alert flags, timers, and state pass through untouched;
    # Wi-Fi disagreement only adds a band re-query and an extra check.
    assist = FusionAssist(fusion=fusion)
    if wifi_label == UNKNOWN:
        return assist
    try:
        label = ActivityLabel(wifi_label)
    except ValueError:
        return assist
    compatible = _BED_PRESENT_COMPATIBLE if bed_present else _BED_ABSENT_COMPATIBLE
    if label not in compatible:
        assist.request_band_recheck = True
        assist.trigger_extra_check = True
    return assist
