from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

SCOPE_P4 = "P4"


class CsiAnchorEngineProtocol(Protocol):
    def process(self, sample: object) -> object: ...


@dataclass(frozen=True)
class CsiAnchorRequest:
    bed_present: bool
    pillow_calm: bool
    wristband_stillness: bool
    csi_energy: float
    csi_noise_ratio: float


@dataclass(frozen=True)
class CsiAnchorDecision:
    denoise_active: bool
    scope: str = SCOPE_P4
    evidence_anchors: tuple[str, ...] = ()


class CsiCrossModalAnchor:
    """Research-track P4-only wrapper for pillow/wristband-anchored CSI denoising.

    This interface produces non-urgent denoise hints only. It never emits P1/P2
    triggers and must never be imported by the deterministic critical path.
    """

    def __init__(self, noise_ratio_threshold: float = 0.55) -> None:
        self.noise_ratio_threshold = float(noise_ratio_threshold)

    def decide(self, request: CsiAnchorRequest) -> CsiAnchorDecision:
        anchors = ["pillow_calm"] if request.pillow_calm else []
        if request.wristband_stillness:
            anchors.append("wristband_stillness")
        denoise_active = (
            request.bed_present
            and request.pillow_calm
            and request.wristband_stillness
            and request.csi_noise_ratio >= self.noise_ratio_threshold
            and not request.csi_energy <= 0.0
        )
        return CsiAnchorDecision(
            denoise_active=denoise_active,
            scope=SCOPE_P4,
            evidence_anchors=tuple(anchors),
        )
