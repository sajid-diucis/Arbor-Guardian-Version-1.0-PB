# AI-BOM / Model Card — MedGemma Pipeline Adapter

| Field | Value |
| --- | --- |
| Component | `services/medgemma_pipeline/` |
| Base model | `google/medgemma-4b-it` |
| Adapter | `medgemma-qlora-v1` (QLoRA, 4-bit NF4, `r=16`, `lora_alpha=16`, `lora_dropout=0.05`, `all-linear`) |
| Serving | OpenAI-compatible vLLM (`infra/vllm/docker-compose.vllm.yml`) |
| Quantization | 4-bit NF4 with double quantization; weights ≈ **2.5–3.5 GB** on one NVIDIA L4 |
| Training config | `ml/medgemma/config/medgemma_qlora_v1.yaml` (`bf16`, gradient checkpointing, seed `42`) |
| Adapter provenance | SHA-256 of every adapter file recorded in `artifact_metadata.adapter_sha256` |

## Intended use (narrow)

- Generate **non-diagnostic** bilingual (Bangla/English) wellness briefs for **P4** CUSUM-drift
  digests, Dhaka heat digests, and pre-consultation clinician context.
- Propose **draft-only** Track-B knowledge-graph edges that always carry
  `DRAFT_PENDING_HUMAN_CONFIRM` and require human approval before Neo4j commit.
- Operate strictly downstream of Stage 1. Stage 1 (`Student-t v=5`, masked `AR(1)`, `T_i,95`,
  `CUSUM`) owns every threshold and escalation decision.

## Prohibited uses (hard boundaries)

- **P1 / P2 emergencies** — `services/medgemma_pipeline/` must never be imported or invoked by
  `ingestion_adapter.py`, Local Safety Gate, or `actuation_worker.py`. The zero-LLM critical path
  remains deterministic ECDSA + policy + telecom.
- Diagnosing disease, prescribing, recommending medication/dose changes, or overruling Stage 1
  thresholds.
- Vending generated text when `consent_status == "PROFILING_OPT_OUT"` (pipeline returns
  `SUPPRESSED_PROFILING_OPT_OUT`) or `REVOKED`.
- Processing unscrubbed text: all prompt material passes `phi_scrubber.py` first.

## Data & provenance

- Training seed: `ml/medgemma/sample_dataset.jsonl` — **100% synthetic demo seed**, never
  production PHI. The production dataset must be swapped for a clinician-reviewed corpus before
  release; every record must pass `dataset_schema.py` (≥20% diagnostic-refusal hard negatives,
  zero raw PHI).
- Adapter epochs are tracked via SHA-256 in `artifact_metadata.adapter_sha256` for rollback.

## Compliance

- Every `MedGemmaBriefResponse` carries the EU AI Act Art. 50 disclosure
  `"AI-generated wellness summary — not a medical diagnosis"` and an overreliance reminder.
- GDPR/PDPA 2026 alignment: deterministic PHI scrubbing (`+880`, 10/17-digit NID, email/address)
  before prompt construction; optional Presidio + XLM-RoBERTa hooks; `PROFILING_OPT_OUT` honored.
- No raw biometrics (audio PCM/MFCC/sEMG) ever enter the prompt.

## Rollback procedure

1. Stop the overlay: `docker compose -f infra/vllm/docker-compose.vllm.yml down`.
2. If the adapter hash changes unexpectedly, refuse to serve (`adapter_sha256` mismatch fails
   closed).
3. Without vLLM, `service.py` emits a deterministic bilingual template fallback with the same
   Art. 50 disclosures — zero crash and zero LLM dependency.
