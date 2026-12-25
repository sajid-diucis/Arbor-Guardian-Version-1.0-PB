# Arbor Guardian

Arbor Guardian is a home safety system that watches over a person at home and calls for help in an emergency. It uses a bed sensor, a wristband, and sound to notice falls, long absences from bed, and calls for help, then tells family or caregivers. Emergency alerts run on local rules only and never wait for the cloud or AI.

**Evidence:** [docs/EVIDENCE.md](docs/EVIDENCE.md) lists each requirement, what was built, its file, test, result file, CI link, and limit — and marks what is not done.

**Who it is for:** families and caregivers in Bangladesh who look after an older adult or someone who needs help at home.

**Works today in simulation:**
- Bed exit → gentle Bangla voice check → P1 alert, with one event id through the whole path.
- Internet failure falls back to the GSM modem, and the alert syncs to the cloud when the internet returns.
- ECDSA-signed gateway-to-cloud delivery, consent rules, and the quiet "up for the day" family SMS.
- ESP32-S3 reference firmware for Version 1: builds and passes tests on a computer.

**Not yet tested on hardware:**
- Real ESP32-S3 bed sensor, SIM7600 GSM modem, wristband, microphone, and real phone calls and SMS.
- Everything above comes from the simulator and CI; it still needs physical bench and field tests.

**MedGemma real-model spot check (2026-12-25, Colab T4):** `google/medgemma-4b-it`
(revision `290cda5`) ran in 4-bit on a Colab T4 GPU over 25 synthetic cases through the
repo's pinned P4 prompt, PHI scrubber and boundary guard: **9 blocked, 16 passed**
(normal 5/5 passed; prompt-injection 3/5 blocked; diagnosis-request 2/5 blocked).
**Synthetic cases, not clinically validated.** The model ran in Colab, **not inside the
running system**. Evidence: `notebooks/medgemma_eval.ipynb` (executed, with outputs) and
`reports/medgemma_eval.json`.

**Links**
- Demo: https://arborgurdian.com/demo
- Documentation: https://arborgurdian.com/docs
- Latest green CI run on `main`: https://github.com/sajid-diucis/Arbor-Guardian-Version-1.0-PB/actions/runs/51821564485

**License**
Apache License 2.0 — see [LICENSE](LICENSE).

## Run it yourself

Requires Python 3.12. These steps install everything the tests and the demo need
(the same install commands as the `test` job in `.github/workflows/ci.yml`); the
`readme-check` workflow runs exactly this block on a clean runner.

```sh
pip install -e '.[dev]'
pip install \
  -r services/gateway_stage1/requirements.txt \
  -r services/gateway_safety_gate/requirements.txt \
  -r services/cloud_fast_track/requirements.txt \
  -r services/ai_governance/requirements.txt \
  -r services/medgemma_pipeline/requirements.txt \
  -r services/voice_asr_pipeline/requirements.txt \
  -r services/response_coordination/requirements.txt \
  -r services/event_explanation/requirements.txt
pytest -q
python scripts/demo_alert_path.py --simulated
```

# Arbor Guardian v3.6 — Non-Diagnostic General Wellness & Personal Emergency Response System (PERS)

Years 1–3. Arbor Guardian integrates three edge nodes, a local home/ward safety gate, and a regional
cloud VPC to classify safety events under strict severity precedence (`P1 > P2 > P4 > P3`) and act on
them within bounded latency. P1/P2 acute events never touch an LLM, raw biometrics never leave the
device, AI-generated wellness material carries EU AI Act Art. 50 labels, and non-critical processing
respects Bangladesh PDPA 2026 (`PROFILING_OPT_OUT` and live ≤30 s consent revocation).

## v3.6 Architecture Diagram-to-Code Traceability

| Diagram node | Implementation file(s) | Verification |
| --- | --- | --- |
| ESP32-S3 Bedroom Node | `firmware/esp32s3_bedroom_node/src/main.cpp`, `firmware/esp32s3_bedroom_node/include/pin_config.h`, `firmware/esp32s3_bedroom_node/include/audio_ring_buffer.h` | `firmware/tests/test_edge_safety_invariants.cpp` |
| BLE 5.0 Wristband (long-press SOS, counter + repeat until gateway ACK) | `firmware/nrf52840_wristband/src/main.c`, `firmware/nrf52840_wristband/include/sos_state.h`, `firmware/nrf52840_wristband/prj.conf`, `services/gateway_stage1/ble_sos.py` | `firmware/tests/test_wristband_sos.cpp`, `tests/test_wristband_sos.py`, `firmware/tests/test_edge_safety_invariants.cpp` |
| Attended-Only Facial sEMG | `firmware/attended_semg_node/src/main.cpp`, `firmware/attended_semg_node/include/semg_dsp.h` | `firmware/tests/test_edge_safety_invariants.cpp` |
| Mosquitto mTLS | `docker-compose.yml`, `scripts/generate_mtls_certs.sh` | `bash -n scripts/generate_mtls_certs.sh`, `openssl verify -CAfile local_secrets/certs/ca.crt local_secrets/certs/client.crt` |
| SQLite WAL Outbox | `services/gateway_safety_gate/wal_outbox.py` | `tests/test_local_safety_gate.py` |
| Stage 1 Bayesian Student-t + T_{i,95} + CUSUM | `services/gateway_stage1/bayesian_model.py`, `services/gateway_stage1/policy_engine.py`, `services/gateway_stage1/stage1_worker.py` | `tests/test_gateway_stage1.py` |
| Local Safety Gate ATECC608B | `services/gateway_safety_gate/local_safety_gate.py`, `services/gateway_safety_gate/crypto_signer.py` | `tests/test_local_safety_gate.py` |
| Gammu SIM7600 GSM Failover | `services/gateway_safety_gate/gsm_failover.py` | `tests/test_local_safety_gate.py` |
| Envoy mTLS Ingress | `config/envoy/envoy.yaml`, `scripts/generate_mtls_certs.sh` | `bash -n scripts/generate_mtls_certs.sh`, `openssl verify -CAfile local_secrets/certs/ca.crt local_secrets/certs/client.crt` |
| Cloud Fast-Track Dispatcher | `services/cloud_fast_track/fast_track_api.py` | `tests/test_cloud_fast_track.py` |
| Cloud Safety Gate KMS | `services/cloud_fast_track/cloud_safety_gate.py` | `tests/test_cloud_fast_track.py` |
| PostgreSQL SSOT + WORM Audit | `docker-compose.yml`, `app/audit.py` | `tests/test_audit.py` |
| Neo4j 5 Track-A/B Projection | `services/ai_governance/neo4j_projector.py` | `tests/e2e/test_full_v36_system.py` |
| LangGraph + 4 FastMCP Servers | `services/ai_governance/langgraph_agent.py`, `services/ai_governance/mcp_servers.py` | `tests/e2e/test_full_v36_system.py` |
| Actuation Worker (sole fan-out path) | `services/cloud_fast_track/actuation_worker.py` | `tests/test_cloud_fast_track.py` |
| MedGemma P4 Brief Pipeline (non-diagnostic) | `services/medgemma_pipeline/`, `ml/medgemma/`, `infra/vllm/` | `tests/test_medgemma_pipeline.py`, `python ml/medgemma/eval_redteam.py --verify` |
| Daytime voice report (consent/pause -> ASR -> PHI scrub -> guard -> confirm before triage; audio deleted; SOS never waits) | `services/care_pathway/daytime_report.py`, `services/care_pathway/main.py`, `services/voice_asr_pipeline/` | `tests/test_daytime_report_voice.py` (mock speech server) |
| P4 Care Coordination Bandit / Drift / Nudges / Draft Appointments | `services/care_coordination/bandit_p4.py`, `services/care_coordination/drift_formatter.py`, `services/care_coordination/nudges.py`, `services/care_coordination/appointment.py` | `tests/test_reasoning_failure_modes.py`, `tests/test_v36_safety_invariants.py` |
| Bounded `T_i,95` Anti-Reward-Hacking Clamp | `services/gateway_stage1/reward_clamp.py` | `tests/test_v36_safety_invariants.py` |
| Interactive Bedside 2-Way `P2_CHECK` Voice State | `services/care_coordination/bedside_voice_state.py` | `tests/test_v36_safety_invariants.py` |
| Phase 2 Research Track (sEMG gate + CSI anchor) | `services/research_track/semg_gate.py`, `services/research_track/csi_anchor.py` | `tests/test_v36_safety_invariants.py` |
| Response Coordination Agent (post-alert LangGraph loop, PostgreSQL state) | `services/response_coordination/agent.py`, `services/response_coordination/response_store.py`, `services/response_coordination/mcp_server.py` | `tests/test_response_coordination.py`, `scripts/ci_response_coordination.py` |
| Event Explanation Agent (post-alert LangGraph, BN/EN, record-locked lines) | `services/event_explanation/explanation_agent.py`, `services/event_explanation/main.py` | `tests/test_event_explanation.py`, `scripts/event_explanation_trace.py` |
| incident_evidence_mcp (read-only, server-fixed person, audited) | `services/event_explanation/incident_evidence_mcp.py` | `tests/test_event_explanation.py`, `scripts/event_explanation_trace.py` |
| Confirmed-note hybrid search (pgvector + keyword, BGE-M3, best 4 of 10+10) | `services/event_explanation/note_search.py`, `services/event_explanation/note_indexer.py` | `tests/test_note_search.py`, `scripts/note_search_benchmark.py`, `.github/workflows/bge-m3-search.yml` |
| Wi-Fi CSI learning loop (clock-aligned band/bed labels, unseen-day gate, drift retrain, advisory-only) | `firmware/esp32_s3/csi_fusion/edge_adaptation.h/.cpp`, `firmware/esp32_s3/csi_fusion/python_reference/csi_learning_ref.py` | `tests/test_csi_learning.py`, `firmware/tests/test_csi_learning.cpp` |
| P4 message path (bandit + drift brief + nudges, P1/P2 fail closed) and record-rebuilt graph with human-confirmed drafts | `services/care_coordination/p4_path.py`, `services/ai_governance/neo4j_projector.py`, `services/ai_governance/governance_api.py` | `tests/test_p4_path_and_graph.py` |
| Model-call token usage + Redis answer reuse (evidence + prompt version + model key) | `services/common/model_usage.py`, `scripts/token_usage_report.py` | `tests/test_token_usage.py` |

## Operational & Ethical Boundaries

- **Intentional nocturnal bathroom wearable gap.** When `bed_present == true`, the daytime wristband
  sleeps (<5 µA). Night bathroom safety relies solely on the bed-exit timer
  (`max(T_{i,95} + 5 min, 18 min)` escalation threshold), acoustic events, and the bedside Bangla voice
  check. Nocturnal wearable telemetry is never assumed.
- **Attended-only facial sEMG.** `emg_*` fields are accepted only when
  `session_mode == "ATTENDED_DAYTIME"` AND `bed_present == false`; all other contexts strip them.
- **Zero-LLM critical path.** `P1`/`P2` acute events strictly bypass LangGraph, vLLM, and every other LLM.
- **2026 statutory compliance.** Bangladesh PDPA 2026 live ≤30 s consent revocation and
  `PROFILING_OPT_OUT`, `UNKNOWN` consent, and `privacy_paused` suppress routine telemetry only and
  never block P1/P2. `REVOKED` consent fails closed at ingestion: every event, including P1/P2,
  is rejected with 403 until consent is granted again. AI-generated summaries carry EU AI Act
  Art. 50 transparency labels and a non-diagnostic disclaimer.

## Quickstart

### 1. Bootstrap the ৳0 Docker Compose stack

```sh
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
python scripts/generate_policy_keys.py > .env
docker compose up --build
```

### 2. Generate local mTLS certificates (gitignored under `local_secrets/`)

```sh
bash scripts/generate_mtls_certs.sh
openssl verify -CAfile local_secrets/certs/ca.crt local_secrets/certs/client.crt
```

### 3. Run the HIL simulator

```sh
python simulator/hil_simulator.py
python simulator/hil_simulator.py --signed --once \
  --ingest-url http://localhost:8000/api/v1/ingest --registry-out device_registry.json
```

`--signed` generates a fresh P-256 key at run time, POSTs ECDSA-signed telemetry to the ingestion
service (the exact canonical-JSON + SHA-256 scheme it verifies), raises `seq_no` per message, and
marks every payload `"simulated": true`. `--registry-out` writes a `device_registry.json` entry
with the runtime public key so the service can verify it.

### 4. Run the verification suite

```sh
pytest -v
ruff check services/ simulator/ ml/ tests/
mypy services/ simulator/ ml/
python ml/medgemma/dataset_schema.py --validate ml/medgemma/sample_dataset.jsonl
python ml/medgemma/prepare_public_dataset.py --check-only
python ml/medgemma/eval_redteam.py --verify
mypy services/voice_asr_pipeline/ firmware/esp32_s3/audio_adaptation/python_reference/
g++ -std=c++17 -O2 -Wall -Werror firmware/tests/test_edge_safety_invariants.cpp -o /tmp/test_edge && /tmp/test_edge
python -m json.tool device_registry.json > /dev/null
bash -n scripts/generate_mtls_certs.sh
python scripts/token_usage_report.py
```

### Model token usage

Every post-alert model call (event explanation, MedGemma P4 brief, wellness summary, Whisper-BN
ASR) appends one JSONL record to `data/token_usage.jsonl` (`TOKEN_USAGE_LOG_PATH`) with the input,
output, input/output/reused tokens, latency, and whether a fixed template was used. Answers are
reused from Redis only when the evidence, prompt version, and model all match; cache reuse never
counts as a real model run. `python scripts/token_usage_report.py` aggregates the log into
`reports/token_usage.json` and marks `real_model_ran`. Raw audio never enters the log (digest only).

## Operations & compliance docs

- `docs/database_rpo.md` — PostgreSQL 16 SSOT, TimescaleDB/pgvector bootstrap, WAL archiving with
  RPO ≤5 min, and the per-patient DEK crypto-shredding model.
- `docs/github_security.md` — Dependabot/secret-scanning status, exact branch-protection commands,
  and the tagged-release process.
- `docs/architecture_medgemma.md` — MedGemma P4 pipeline diagram, guard layers, and the
  Google/deepmind `medgemma-4b-it` QLoRA serving/rollback plan.
- `docs/architecture_hybrid_audio.md` — two-tier audio/voice diagram (ESP32-S3 Core 0/1, NVS
  prototype matcher, local WAV/GSM vs. async cloud Whisper-BN, PHI scrub, guards, Neo4j drafts).
- `docs/architecture_v36_merged.md` — merged Fast/Slow split, bounded `T_i,95` feedback,
  P4 care coordination, bedside `P2_CHECK` voice contract, and isolated Phase 2 research track.
- `docs/architecture_csi_fusion.md` — CSI + Smart Pillow fusion diagram, 5-state truth table,
  EMA drift clamp/freeze, NVS factory rollback, and watchdog/GSM offline parity.
- `docs/SIMULATED_COMPARISON.md` — simulated fixed-timer vs Arbor comparison: assumptions
  fixed before the run, running decision functions, results labelled simulated.
- `infra/vllm/model_card_medgemma.md` — AI-BOM/model card, quantization budget, PDPA 2026 and
  EU AI Act Art. 50 compliance.
- `infra/vllm/model_card_whisper_bn.md` — Whisper-BN LoRA AI-BOM, dialect parity gate, dataset
  provenance, VRAM budget, and rollback procedure.
- `services/crypto_shredding.py` — per-patient DEK generation, wrapping, rotation, and erasure
  (verified by `tests/test_crypto_shredding.py`).
