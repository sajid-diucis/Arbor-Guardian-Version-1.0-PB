"""Non-diagnostic MedGemma pipeline for Arbor Guardian P4 briefs.

P1/P2 acute events NEVER import or use this package: the whole service is pinned
to the non-urgent wellness/pre-consultation track and always emits EU AI Act
Art. 50 transparency metadata.
"""

from medgemma_pipeline.schemas import (
    ART50_DISCLOSURE,
    OVERRELIANCE_REMINDER,
    MedGemmaBriefRequest,
    MedGemmaBriefResponse,
    TrackBDraftPayload,
)
from medgemma_pipeline.service import PIPELINE_SUPPRESSED_STATUS, MedGemmaPipeline

__all__ = [
    "ART50_DISCLOSURE",
    "OVERRELIANCE_REMINDER",
    "MedGemmaBriefRequest",
    "MedGemmaBriefResponse",
    "MedGemmaPipeline",
    "PIPELINE_SUPPRESSED_STATUS",
    "TrackBDraftPayload",
]

__version__ = "1.0.0"
