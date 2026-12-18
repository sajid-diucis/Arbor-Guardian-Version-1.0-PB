"""Versioned prompt registry for the MedGemma P4 and Track-B pipeline."""

from medgemma_pipeline.prompts.registry import (
    TASK_P4_BRIEF,
    TASK_TRACK_B_DRAFT,
    PromptRegistry,
    PromptRegistryError,
    verify_evidence_references,
)

__all__ = [
    "TASK_P4_BRIEF",
    "TASK_TRACK_B_DRAFT",
    "PromptRegistry",
    "PromptRegistryError",
    "verify_evidence_references",
]
