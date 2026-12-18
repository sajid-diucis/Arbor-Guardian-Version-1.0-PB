# Hybrid Audio & Voice AI — Two-Tier Architecture

Tier 1 is the ESP32-S3 deterministic edge path (P1/P2 never leave the MCU). Tier 2 is the
consented, non-urgent cloud Bangla ASR path (Whisper-LoRA -> PHI scrub -> safety guard ->
LangGraph/Neo4j Track-B drafts). The two tiers share no latency budget and no code path.

```mermaid
flowchart LR
  MIC[INMP441 I2S mic<br/>GPIO15/16/17] --> CORE1[ESP32-S3 Core 1<br/>I2S DMA + <1.5s SRAM purge + INT8 TFLite Micro]
  CORE1 --> MATCH[Frozen backbone + NVS prototype matcher]
  MATCH -->|P1/P2 bangla_help_kws / impact+stillness / distress groan| WAV[<300ms local Bangla WAV]
  WAV --> GSM[SIM7600 / Local Safety Gate]
  CORE0[ESP32-S3 Core 0<br/>WiFi mTLS MQTT + heartbeat] --> GW[Gateway mTLS]
  MATCH -->|non-urgent, consented, online only| GW
  GW --> ASR[Cloud async Whisper-BN LoRA<br/>ap-south VPC on NVIDIA L4]
  ASR --> SCRUB[PHI scrub: Presidio + Bangla regex + XLM-R NER hook]
  SCRUB --> GUARD[Safety guard: Llama-Guard-3-1B + DeBERTa-v3-small]
  GUARD --> LG[LangGraph non-urgent actions]
  GUARD --> NEO[Neo4j Track-B draft<br/>DRAFT_PENDING_HUMAN_CONFIRM]
  LG --> UI[Caregiver notification<br/>EU AI Act Art. 50 label]
```

## Hard boundaries

- P1/P2 detection is 100% deterministic on Core 1: decision budget `<500ms`, local Bangla WAV
  trigger `<300ms`. Cloud Whisper, LangGraph, and MedGemma are never on this path.
- Raw PCM is overwritten in SRAM within `<1.5s`; only consented short utterances transmit, over
  mTLS, and are zeroized immediately after transcription.
- `GPIO9` privacy pause or `consent_status=REVOKED` halts capture/adaptation/cloud ASR;
  `PROFILING_OPT_OUT` additionally disables cloud reasoning and Neo4j logging while local
  emergency keywords stay operational.
- Cloud transcripts are non-diagnostic by construction; all notifications carry the Art. 50
  disclosure and graph drafts stay `DRAFT_PENDING_HUMAN_CONFIRM`.

## Code traceability

| Component | File | Verification |
| --- | --- | --- |
| Dual-core pinning | `firmware/esp32_s3/audio_adaptation/core_layout.h` | static_assert dual-core assignment |
| Prototype matcher (C++) | `firmware/esp32_s3/audio_adaptation/prototype_matcher.h/.cpp` | `g++ -std=c++17 -Wall -Werror` local compile |
| Prototype matcher reference | `firmware/esp32_s3/audio_adaptation/python_reference/prototype_matcher_ref.py` | `test_prototype_matcher_onboarding_and_nvs_size` |
| False-alarm noise floor | `PrototypeMatcherRef.add_noise_embedding` + emergency rule | `test_false_alarm_noise_never_suppresses_emergency_keyword` |
| ASR contracts | `services/voice_asr_pipeline/schemas.py` | `test_audio_purge_and_deletion_flag`, `test_response_carries_art50_disclosure` |
| Whisper client + zeroization | `services/voice_asr_pipeline/whisper_client.py` | `test_whisper_failure_falls_back_cleanly` |
| ASR routing | `services/voice_asr_pipeline/router.py` | `test_consent_and_privacy_pause_enforcement` |
| Zero-LLM isolation | `tests/test_hybrid_audio_pipeline.py` | `test_zero_llm_isolation_from_voice_asr` |
| Whisper LoRA config | `ml/whisper_bn/whisper_bn_lora_v1.yaml` | YAML parse in CI |
| ASR dataset provenance | `ml/whisper_bn/dataset_sources_bn_asr.yaml` | YAML parse in CI |
| Whisper model card | `infra/vllm/model_card_whisper_bn.md` | AI-BOM review |

## Fallback posture

- Cloud Whisper timeout/500/circuit-open degrades to `CLOUD_UNAVAILABLE` with zero unhandled
  exceptions; edge P1/P2, local WAV playback, and GSM failover are unaffected.
- GUI only renders cloud-generated caregiver notifications when the Art. 50 disclosure and
  non-diagnostic label are present.
