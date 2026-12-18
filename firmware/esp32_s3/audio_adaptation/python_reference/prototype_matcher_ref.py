"""Deterministic Python reference for the ESP32-S3 prototype matcher.

This mirrors `prototype_matcher.h/.cpp` 1:1 so CI can validate the matching,
debounce, false-alarm noise-adaptation floor, and NVS serialization logic
without any embedded hardware. Keep behavior identical when editing either side.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

DEFAULT_EMBEDDING_DIM = 64
DEFAULT_MAX_NOISE_ENTRIES = 32
MAX_INTENT_COUNT = 8
INTENT_LABEL_LENGTH = 24
DEFAULT_MATCH_THRESHOLD = 0.78
NOISE_SUPPRESSION_THRESHOLD = 0.90
DEFAULT_DEBOUNCE_MS = 150
EMERGENCY_INTENT = "bangla_help_kws"
# Centroids + labels + per-intent thresholds only; bounded under one 4 KB NVS page.
MAX_NVS_PROTOTYPE_BLOB_BYTES = 4096
_FLOAT32 = struct.Struct("<f")
_UINT8 = struct.Struct("<B")


@dataclass
class _Prototype:
    centroid: list[float]
    threshold: float = DEFAULT_MATCH_THRESHOLD
    enrollment_count: int = 0


def _l2_norm(vector: list[float]) -> float:
    return math.sqrt(sum(value * value for value in vector))


def _normalize(vector: list[float]) -> list[float]:
    norm = _l2_norm(vector)
    scale = 1.0 / norm if norm > 1e-6 else 1.0
    return [value * scale for value in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=False))


class PrototypeMatcherRef:
    """Reference implementation with the same constants and rules as the C++ class."""

    def __init__(
        self,
        dim: int = DEFAULT_EMBEDDING_DIM,
        max_noise_entries: int = DEFAULT_MAX_NOISE_ENTRIES,
    ) -> None:
        self.dim = dim
        self.max_noise_entries = max_noise_entries
        self.prototypes: dict[str, _Prototype] = {}
        self.noise_profiles: list[list[float]] = []
        self.last_trigger_ms: dict[str, int] = {}

    def enroll(self, intent: str, embedding: list[float]) -> bool:
        if len(embedding) != self.dim:
            return False
        unit = _normalize(embedding)
        prototype = self.prototypes.get(intent)
        if prototype is None:
            if len(self.prototypes) >= MAX_INTENT_COUNT:
                return False
            prototype = _Prototype(centroid=[0.0] * self.dim)
            self.prototypes[intent] = prototype
        count = float(prototype.enrollment_count)
        merged = [
            (prototype.centroid[i] * count + unit[i]) / (count + 1.0)
            for i in range(self.dim)
        ]
        prototype.centroid = _normalize(merged)
        prototype.enrollment_count = min(prototype.enrollment_count + 1, 255)
        return True

    def add_noise_embedding(self, embedding: list[float]) -> bool:
        if len(embedding) != self.dim:
            return False
        self.noise_profiles.append(_normalize(embedding))
        if len(self.noise_profiles) > self.max_noise_entries:
            self.noise_profiles.pop(0)
        return True

    def set_threshold(self, intent: str, threshold: float) -> bool:
        if threshold <= 0.0 or threshold > 1.0 or intent not in self.prototypes:
            return False
        self.prototypes[intent].threshold = threshold
        return True

    def threshold_for(self, intent: str) -> float:
        prototype = self.prototypes.get(intent)
        if prototype is None:
            return DEFAULT_MATCH_THRESHOLD
        return prototype.threshold

    def noise_entry_count(self) -> int:
        return len(self.noise_profiles)

    def _best_prototype(self, unit: list[float]) -> tuple[str, float] | None:
        best_intent = ""
        best_score = -2.0
        for intent, prototype in self.prototypes.items():
            score = _cosine(prototype.centroid, unit)
            if score > best_score:
                best_score = score
                best_intent = intent
        if not best_intent:
            return None
        return best_intent, best_score

    def classify(self, embedding: list[float], now_ms: int = 0) -> dict[str, object]:
        if len(embedding) != self.dim:
            return {
                "intent": "",
                "score": 0.0,
                "matched": False,
                "noise_suppressed": False,
                "triggered": False,
            }
        unit = _normalize(embedding)
        best = self._best_prototype(unit)
        if best is None:
            return {
                "intent": "",
                "score": 0.0,
                "matched": False,
                "noise_suppressed": False,
                "triggered": False,
            }
        intent, score = best
        noise_sim = max((_cosine(noise, unit) for noise in self.noise_profiles), default=-2.0)
        noise_suppressed = intent != EMERGENCY_INTENT and noise_sim >= NOISE_SUPPRESSION_THRESHOLD
        threshold = self.threshold_for(intent)
        last = self.last_trigger_ms.get(intent, 0)
        debounced = last == 0 or (now_ms - last) >= DEFAULT_DEBOUNCE_MS
        triggered = not noise_suppressed and score >= threshold and debounced
        if triggered:
            self.last_trigger_ms[intent] = now_ms
        return {
            "intent": intent,
            "score": score,
            "matched": True,
            "noise_suppressed": noise_suppressed,
            "triggered": triggered,
        }

    def serialized_prototype_size(self) -> int:
        per_intent = (
            self.dim * _FLOAT32.size
            + _FLOAT32.size
            + 2 * _UINT8.size
            + INTENT_LABEL_LENGTH
        )
        return MAX_INTENT_COUNT * per_intent

    def encode_prototypes(self) -> bytes:
        blob = bytearray(self.serialized_prototype_size())
        offset = 0
        items = list(self.prototypes.items())
        for index in range(MAX_INTENT_COUNT):
            occupied = index < len(items)
            if occupied:
                intent, prototype = items[index]
                centroid = prototype.centroid
                count = prototype.enrollment_count
                threshold = prototype.threshold
            else:
                intent = ""
                centroid = [0.0] * self.dim
                count = 0
                threshold = DEFAULT_MATCH_THRESHOLD
            for value in centroid:
                _FLOAT32.pack_into(blob, offset, value)
                offset += _FLOAT32.size
            _FLOAT32.pack_into(blob, offset, threshold)
            offset += _FLOAT32.size
            _UINT8.pack_into(blob, offset, 1 if occupied else 0)
            offset += _UINT8.size
            _UINT8.pack_into(blob, offset, count)
            offset += _UINT8.size
            label = intent.encode("utf-8")[: INTENT_LABEL_LENGTH - 1]
            blob[offset : offset + len(label)] = label
            offset += INTENT_LABEL_LENGTH
        return bytes(blob)

    @classmethod
    def decode_prototypes(cls, blob: bytes) -> PrototypeMatcherRef:
        matcher = cls()
        expected = matcher.serialized_prototype_size()
        if len(blob) != expected:
            raise ValueError(
                f"NVS prototype blob size mismatch: got {len(blob)}, expected {expected}"
            )
        offset = 0
        for _ in range(MAX_INTENT_COUNT):
            centroid: list[float] = []
            for _ in range(matcher.dim):
                centroid.append(_FLOAT32.unpack_from(blob, offset)[0])
                offset += _FLOAT32.size
            threshold = _FLOAT32.unpack_from(blob, offset)[0]
            offset += _FLOAT32.size
            occupied = _UINT8.unpack_from(blob, offset)[0] != 0
            offset += _UINT8.size
            count = _UINT8.unpack_from(blob, offset)[0]
            offset += _UINT8.size
            label_bytes = blob[offset : offset + INTENT_LABEL_LENGTH].rstrip(b"\x00")
            offset += INTENT_LABEL_LENGTH
            if occupied and label_bytes:
                intent = label_bytes.decode("utf-8")
                matcher.prototypes[intent] = _Prototype(
                    centroid=centroid,
                    threshold=threshold,
                    enrollment_count=int(count),
                )
        return matcher
