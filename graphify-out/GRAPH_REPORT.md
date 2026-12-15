# Graph Report - Arbor-Guardian-Version-1.0-PB  (2026-12-15)

## Corpus Check
- Corpus is ~7,718 words - fits in a single context window. You may not need a graph.

## Summary
- 429 nodes · 991 edges · 14 communities (12 shown, 2 thin omitted)
- Extraction: 87% EXTRACTED · 13% INFERRED · 0% AMBIGUOUS · INFERRED: 130 edges (avg confidence: 0.91)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Gateway Safety Gate & GSM Failover
- Telemetry & Severity Models
- Docker Compose Services
- Constitution & Safety Gates
- Stage 1 Policy & Worker
- API & Wellness LLM Path
- Policy Engine & Hash
- Stage 1 Bayesian Model
- WORM Audit Log
- Consent Management
- GSM Modem Driver
- Edge Telemetry & Biomechanical Boundaries
- ATECC608B Crypto Signer
- Packaging

## God Nodes (most connected - your core abstractions)
1. `TelemetryEvent` - 27 edges
2. `Severity` - 24 edges
3. `WalOutbox` - 21 edges
4. `GatePolicy` - 20 edges
5. `make_event()` - 20 edges
6. `LocalSafetyGate` - 19 edges
7. `GSMFailoverService` - 18 edges
8. `PolicyEngine` - 17 edges
9. `WormAuditLog` - 16 edges
10. `Stage1Worker` - 16 edges

## Surprising Connections (you probably didn't know these)
- `gateway_stage1 requirements.txt` --conceptually_related_to--> `Local Safety Gate`  [AMBIGUOUS]
  services/gateway_stage1/requirements.txt → AGENTS.md
- `aiomqtt (safety gate dependency)` --semantically_similar_to--> `aiomqtt`  [INFERRED] [semantically similar]
  services/gateway_safety_gate/requirements.txt → AGENTS.md
- `aiomqtt (gateway stage1 dependency)` --semantically_similar_to--> `aiomqtt`  [INFERRED] [semantically similar]
  services/gateway_stage1/requirements.txt → AGENTS.md
- `httpx (safety gate dependency)` --semantically_similar_to--> `httpx`  [INFERRED] [semantically similar]
  services/gateway_safety_gate/requirements.txt → AGENTS.md
- `test_llm_labels_noncritical_summary()` --uses--> `Severity`  [INFERRED]
  tests/test_llm.py → app/models.py

## Import Cycles
- None detected.

## Hyperedges (group relationships)
- **Severity Precedence P1 > P2 > P4 > P3** — agents_p1, agents_p2, agents_p4, agents_p3 [EXTRACTED 1.00]
- **Nocturnal Bathroom Safety Boundary** — agents_bed_exit_timer, agents_acoustic_events, agents_bedside_voice_check [EXTRACTED 1.00]
- **Dual-Gate Policy Parity** — agents_local_safety_gate, agents_cloud_safety_gate, agents_safety_policy_hash, agents_ecdsa_p256 [EXTRACTED 1.00]
- **Off-Device Biometric Redaction Set** — agents_raw_pcm_audio, agents_mfcc, agents_facial_semg [EXTRACTED 1.00]
- **Edge Telemetry Inputs** — agents_daytime_wristband, agents_bed_exit_timer, agents_acoustic_events, agents_bedside_voice_check [EXTRACTED 1.00]

## Communities (14 total, 2 thin omitted)

### Community 0 - "Gateway Safety Gate & GSM Failover"
Cohesion: 0.05
Nodes (24): canonical_json(), ECDSASigner, LocalPEMSigner, sign_payload(), GSMFailoverService, MockGSMDriver, build_gate(), HandleResult (+16 more)

### Community 1 - "Telemetry & Severity Models"
Cohesion: 0.10
Nodes (26): AlertDispatcher, _emg_allowed(), sanitize(), _scrub_fields(), CloudSafetyGate, LocalSafetyGate, CloudReceipt, SafetyDecision (+18 more)

### Community 2 - "Docker Compose Services"
Cohesion: 0.05
Nodes (45): build, depends_on, env_file, environment, ports, context, dockerfile, CLOUD_FAST_TRACK_URL (+37 more)

### Community 3 - "Constitution & Safety Gates"
Cohesion: 0.07
Nodes (45): aiomqtt, Arbor Guardian v3.6 — Global AI Coding Constitution, asyncpg, Bangladesh PDPA 2026, Cloud Safety Gate, ECDSA P-256 Verification, EU AI Act Art. 50 Disclosure Labels, Gateway 2.0s WAN Timeout (+37 more)

### Community 4 - "Stage 1 Policy & Worker"
Cohesion: 0.11
Nodes (15): AlertDetail, GatewayState, PolicyEngine, steadman_heat_index_c(), main(), Stage1Worker, test_consent_rejects_slow_revocation(), base_covariates() (+7 more)

### Community 5 - "API & Wellness LLM Path"
Cohesion: 0.09
Nodes (16): get_settings(), Settings, CriticalPathViolation, summarize_wellness(), cloud_sync(), evaluate_event(), get_consent(), grant_consent() (+8 more)

### Community 6 - "Policy Engine & Hash"
Cohesion: 0.16
Nodes (13): lifespan(), canonical_policy_bytes(), compute_policy_hash(), GatePolicy, GatePolicyError, generate_keypair(), sign_policy(), verify_policy() (+5 more)

### Community 7 - "Stage 1 Bayesian Model"
Cohesion: 0.15
Nodes (4): design_matrix(), HierarchicalBayesianModel, NightlyCUSUM, Prediction

### Community 8 - "WORM Audit Log"
Cohesion: 0.23
Nodes (5): _hash(), _now_iso(), WormAuditLog, test_worm_chain_detects_tamper(), test_worm_chain_verifies()

### Community 9 - "Consent Management"
Cohesion: 0.26
Nodes (4): ConsentManager, ConsentRecord, test_consent_grant_and_revoke(), test_consent_live_bound_default()

### Community 10 - "GSM Modem Driver"
Cohesion: 0.16
Nodes (3): GammuSIM7600Driver, GSMModemDriver, InboundSMS

### Community 11 - "Edge Telemetry & Biomechanical Boundaries"
Cohesion: 0.18
Nodes (11): Acoustic Events, ATTENDED_DAYTIME Session Mode, Bed-Exit Timer T_{i,95}, bed_present Flag, Bedside Voice Check, Daytime Wristband, Raw Facial sEMG Biopotentials (emg_*), MFCCs (+3 more)

## Ambiguous Edges - Review These
- `Local Safety Gate` → `gateway_stage1 requirements.txt`  [AMBIGUOUS]
  services/gateway_stage1/requirements.txt · relation: conceptually_related_to
- `Cloud Safety Gate` → `gateway_safety_gate requirements.txt`  [AMBIGUOUS]
  services/gateway_safety_gate/requirements.txt · relation: conceptually_related_to

## Knowledge Gaps
- **16 isolated node(s):** `arbor-guardian`, `LangGraph`, `vLLM`, `Raw PCM Audio`, `MFCCs` (+11 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 106 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **2 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Arbor Guardian v3.6 PERS Overview` connect `Constitution & Safety Gates` to `Edge Telemetry & Biomechanical Boundaries`?**
  _High betweenness centrality (0.131) - this node is a cross-community bridge._
- **Are the 9 inferred relationships involving `TelemetryEvent` (e.g. with `AlertDispatcher` and `_emg_allowed()`) actually correct?**
  _`TelemetryEvent` has 9 INFERRED edges - model-reasoned connections that need verification._
- **What connects `arbor-guardian`, `LangGraph`, `vLLM` to the rest of the system?**
  _16 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Gateway Safety Gate & GSM Failover` be split into smaller, more focused modules?**
  _Cohesion score 0.05347985347985348 - nodes in this community are weakly interconnected._
- **Why does `ECDSA P-256 Verification` connect `Constitution & Safety Gates` to `Policy Engine & Hash`?**
  _High betweenness centrality (0.105) - this node is a cross-community bridge._

### Low-confidence Hints
_AMBIGUOUS edges — the extractor was unsure. Verify before acting on these._

- **What is the exact relationship between `Local Safety Gate` and `gateway_stage1 requirements.txt`?**
  _Edge tagged AMBIGUOUS (relation: conceptually_related_to) - confidence is low._
- **What is the exact relationship between `Cloud Safety Gate` and `gateway_safety_gate requirements.txt`?**
  _Edge tagged AMBIGUOUS (relation: conceptually_related_to) - confidence is low._