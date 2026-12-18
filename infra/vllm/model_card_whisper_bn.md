# AI-BOM / Model Card — Whisper-BN Regional ASR Adapter

| Field | Value |
| --- | --- |
| Component | `services/voice_asr_pipeline/` |
| Base model | `openai/whisper-small` |
| Adapter | `whisper-bn-lora-v1` (LoRA `r=16`, `alpha=32`, `dropout=0.05`, `q/v/out` projections) |
| Serving | `ap-south` VPC vLLM/Triton OpenAI-compatible endpoint, 1x NVIDIA L4 |
| Precision | `bf16` with gradient checkpointing; VRAM budget ~6-8 GB incl. activation headroom |
| Training config | `ml/whisper_bn/whisper_bn_lora_v1.yaml` |
| Dataset manifest | `ml/whisper_bn/dataset_sources_bn_asr.yaml` |

## Intended use (narrow)

- Transcribe short, consented, non-urgent Bangla utterances (e.g., `"পানি খাব"`) for caregiver
  notifications and Track-B draft extraction.
- Support Standard Dhaka, Sylheti, and Chittagonian dialects with a `<=5.0%` parity gate.

## Prohibited uses (hard boundaries)

- P1/P2 acute detection: the zero-LLM edge path owns `bangla_help_kws`, impact+stillness, and
  distress groan, on ESP32-S3 Core 1 only.
- Diagnostics, prescription, dosing advice, or any clinical claim.
- Transcription when `privacy_paused=True`, `consent_status=REVOKED`, or
  `consent_status=PROFILING_OPT_OUT`.
- Storing raw audio/MFCC beyond the transient in-memory window.

## Data & privacy

- `OpenSLR 53` — CC BY-SA 4.0, ~196K Bengali utterances (filtered, NFC-normalized).
- `Mozilla Common Voice (bn)` — CC0-1.0; validated clips only, PHI-scrubbed.
- Future consented elderly hypophonia corpus — proprietary, two-party Bangla consent only,
  5-20 h planned, zero raw audio committed to Git.
- Raw audio is zeroized immediately after transcription; `VoiceASRResponse.raw_audio_deleted` is
  hard-locked to `True`.

## Compliance

- Every cloud-generated caregiver notification carries the EU AI Act Art. 50 disclosure.
- `PROFILING_OPT_OUT` disables cloud ASR reasoning and Neo4j writes; local emergency keywords
  remain active.
- Fairness: per-dialect WER parity gap `<=5.0%`; red-team diagnostic-leakage catch `>=99%`.

## Rollback procedure

1. Set `VOICE_ASR_ENABLED=false` to disable Tier 2; edge P1/P2 and WAV playback keep working.
2. Adapter SHA-256 mismatch fails closed (`artifact_metadata.adapter_sha256`).
3. Re-download/refine datasets from the manifest; retrain only with the pinned config seed.
