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

Three-stage, reproducible data strategy:

- **Stage A — offline CI seed:** `ml/medgemma/sample_dataset.jsonl` is a **100% synthetic demo
  seed** (12 records, 4 refusal hard-negatives). It keeps CI fast and fully offline and must never
  carry production PHI.
- **Stage B — public dataset prep:** `ml/medgemma/prepare_public_dataset.py` downloads, filters,
  PHI-scrubs, and guard-converts the public sources declared in `ml/medgemma/dataset_sources.yaml`
  into `artifacts/medgemma_prepared.jsonl` (gitignored) plus a SHA-256 summary manifest.
- **Stage C — production swap:** before release, replace Stages A/B with a clinician-reviewed
  corpus. Every record must pass `ml/medgemma/dataset_schema.py` (≥20% diagnostic-refusal hard
  negatives, zero raw PHI).

### Public Data Provenance & Licensing Table

Raw public data files are **never committed to Git**. Only `dataset_sources.yaml` and the prep
script are versioned.

| Source | License | Language | Rows | Use | Filter policy |
| --- | --- | --- | --- | --- | --- |
| `tasfuuu19/BanglaSleep-CoT` | CC-BY-4.0 | bn/en | 1,885 | Bangla sleep-hygiene/wellness phrasing seed | Drop diagnostic/medication outputs; scrub PHI; relabel Art. 50 non-diagnostic |
| `medalpaca/medical_meadow_wikidoc_patient_information` | `cc` HF-declared; WikiDoc baseline CC BY-SA 3.0 — confirm exact variant | en | 5,942 | Patient-education Q&A phrasing seed | Keep neutral patient-info tone; convert disease/Rx answers to refusal pairs |
| `mustaphounii04/Synthetic-Medical-Text-Summarization` | Unlicense | es/ca | 1,481 | Neutral summarization format seed | Synthetic report inputs only; drop diagnostic summaries; scrub PHI |
| `Bilal-Mamji/Medical-summary` | UNSPECIFIED (manual clearance required) | en | 10,000 | English summarization seed (disabled by default) | Heavy diagnostic/prescriptive strip; convert to refusal pairs |
| `ml/medgemma/sample_dataset.jsonl` | Internal (100% synthetic) | bn/en | 12 | Refusal hard-negatives + CI verification | Committed tiny seed; ≥20% refusals, zero PHI |

- Adapter epochs are tracked via SHA-256 in `artifact_metadata.adapter_sha256` for rollback.
- Every prepared record is re-validated with `dataset_schema.py`; any failure fails closed and no
  JSONL is emitted as a training artifact.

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
