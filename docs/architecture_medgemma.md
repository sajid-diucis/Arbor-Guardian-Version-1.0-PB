# MedGemma Pipeline — Non-Diagnostic P4 Brief Architecture

`services/medgemma_pipeline/` is the only LLM-touching subsystem in Arbor Guardian. It is pinned to
non-urgent P4 wellness/pre-consultation formatting and is structurally incapable of sitting on the
P1/P2 critical path.

```mermaid
flowchart LR
  S1[Stage 1 Student-t v=5<br/>AR(1)/T_i95/CUSUM thresholds] -->|P4 only| C{Consent Check}
  C -->|PROFILING_OPT_OUT / REVOKED| SUP[SUPPRESSED_PROFILING_OPT_OUT]
  C -->|ACTIVE| P[PHI Scrubber<br/>Presidio + Bangla regex + XLM-R NER hook]
  P --> G[Input Guard<br/>Llama-Guard-3-1B hook + regex]
  G -->|blocked| F[Deterministic bilingual fallback]
  G -->|pass| V[vLLM / MedGemma 4-bit QLoRA<br/>temperature=0.1 JSON-schema decoding]
  V --> O[Output Boundary Guard<br/>DeBERTa-v3 hook + clinical ontology regex]
  O -->|violation| F
  O -->|pass| R[Provenance Stamp + Art.50 disclosure]
  F --> R
  R --> UI[Caregiver UI / Track-B DRAFT_PENDING_HUMAN_CONFIRM]
```

## Code traceability

| Pipeline stage | File | Verification |
| --- | --- | --- |
| Consent check (PDPA 2026) | `services/medgemma_pipeline/service.py` | `tests/test_medgemma_pipeline.py::test_profiling_opt_out_bypasses_model` |
| PHI scrubbing | `services/medgemma_pipeline/phi_scrubber.py` | `test_phi_scrubber_masks_phone_and_nid` |
| Input/output guard | `services/medgemma_pipeline/boundary_guard.py` | `test_boundary_guard_blocks_diagnostic_bait` |
| vLLM client + circuit breaker | `services/medgemma_pipeline/client.py` | `test_vllm_timeout_triggers_deterministic_fallback` |
| Deterministic fallback | `services/medgemma_pipeline/fallback_templates.py` | `test_diagnostic_output_triggers_fallback` |
| Response/draft contracts | `services/medgemma_pipeline/schemas.py` | `test_track_b_draft_is_locked_to_pending` |
| QLoRA training | `ml/medgemma/train_qlora.py`, `ml/medgemma/config/medgemma_qlora_v1.yaml` | `python ml/medgemma/train_qlora.py --check-only` |
| Dataset validity | `ml/medgemma/dataset_schema.py`, `ml/medgemma/sample_dataset.jsonl` | `python ml/medgemma/dataset_schema.py --validate ...` |
| Public dataset manifest | `ml/medgemma/dataset_sources.yaml` | `test_dataset_sources_manifest_required_fields` |
| Public dataset prep | `ml/medgemma/prepare_public_dataset.py` | `python ml/medgemma/prepare_public_dataset.py --check-only` |
| Red-team evaluation | `ml/medgemma/eval_redteam.py` | `python ml/medgemma/eval_redteam.py --verify` |
| Regional serving | `infra/vllm/docker-compose.vllm.yml` | YAML parse + `vllm` healthcheck |
| AI-BOM / model card | `infra/vllm/model_card_medgemma.md` | artifact_hash + rollback procedure |

## Two-stage data strategy

The MedGemma adapter is trained and verified from two reproducible data paths, both of which stay
strictly non-diagnostic and PHI-free:

1. **Offline synthetic seed (`ml/medgemma/sample_dataset.jsonl`)** — a tiny, 100% synthetic
   Bangla/English seed used by CI and `dataset_schema.py` with zero network access. It guarantees
   the ≥20% diagnostic-refusal hard-negative ratio and tests the PHI/guard pipeline offline.
2. **Reproducible public prep (`ml/medgemma/prepare_public_dataset.py`)** — declared in
   `ml/medgemma/dataset_sources.yaml`, runs only with `--download`, lazily imports HF `datasets`,
   scrubs PHI via `phi_scrubber.py`, converts diagnostic/prescriptive answers into refusal pairs via
   `boundary_guard.py`, and writes `artifacts/medgemma_prepared.jsonl` plus a SHA-256 summary
   manifest. `--check-only` validates the manifest offline so CI never touches the network.
3. **Live production corpus** — Stages 1–2 are replaced with a clinician-reviewed corpus before any
   production fine-tune; the same `dataset_schema.py` gate (≥20% refusals, zero raw PHI) applies.

Commands:

```sh
python ml/medgemma/prepare_public_dataset.py --check-only   # offline CI validation
python ml/medgemma/prepare_public_dataset.py --dry-run     # show plan, no download
python ml/medgemma/prepare_public_dataset.py --download    # fetch/filter/scrub -> artifacts/
```

## Guarantees

- **Zero-LLM critical path**: `test_zero_llm_critical_path_has_no_medgemma_import` asserts no import
  of `medgemma_pipeline` inside `ingestion_adapter.py`, `local_safety_gate.py`, or
  `actuation_worker.py`.
- **Threshold ownership stays in Stage 1**: the prompt carries Stage 1 statistics as context only;
  the model can never set `T_i,95`, CUSUM, or escalation rules.
- **Track-B is draft-only**: every graph candidate is `DRAFT_PENDING_HUMAN_CONFIRM` and requires an
  approved human confirmation before any Neo4j write.
- **Fallback never crashes**: unreachable/timeout/guard violations resolve to a deterministic
  bilingual template that still carries Art. 50 disclosure and the overreliance reminder.
