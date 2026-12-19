# Arbor Guardian v3.6 — Merged Architecture (Fast/Slow Split + Research Track)

This document consolidates the v3.6 Single-Mode Edge + Downstream Split, bounded
human-in-the-loop feedback, P4-only care coordination, and the strictly isolated
Phase 2 research track. P1/P2 remain deterministic and zero-LLM.

## Hard boundaries

- **Fast Path (P1/P2):** edge tokens -> `gateway_stage1` deterministic rules ->
  `gateway_safety_gate` local sign/WAV/GSM failover. Cloud AI never blocks this path.
- **Slow Path (P4):** hourly/daily batches -> cloud ingestion -> Stage 1 statistics ->
  consent check -> PHI scrub -> prompt registry / MedGemma / GraphRAG -> caregiver
  summaries and Track-B drafts.
- **Research Track:** `ATTENDED_DAYTIME` sEMG and Wi-Fi CSI denoising are isolated in
  `services/research_track/` and must never be imported by Fast Path modules.

## Diagram

```mermaid
flowchart LR
    subgraph Edge["Step 1 — Single-Mode Edge"]
        BED["ESP32-S3 bedroom node<br/>TinyML tokens only"]
        WRIST["nRF52840 wristband<br/>(optional daytime)"]
        BED -->|"purge PCM <1.5 s"| GATE
        WRIST -->|"fall / SOS tokens"| GATE
    end

    subgraph GW["Step 2 — Local Gateway (Fast Path)"]
        GATE["gateway_stage1<br/>Bayesian Student-t v=5 + T_i,95 + CUSUM"]
        LSG["Local Safety Gate<br/>ECDSA P-256 / WAL / WAV / policy_hash"]
        GSM["SIM7600 GSM failover<br/>(offline SMS/call)"]
        GATE -->|"P1/P2 acute envelope"| LSG
        LSG -->|"cloud >2 s or WAN down"| GSM
    end

    subgraph Cloud["Step 3 — Regional Cloud (Slow Path P4)"]
        INGEST["ingestion / mTLS"]
        CONSENT["live consent + PHI scrub"]
        PROMPTS["versioned prompt registry<br/>SHA-256 pinned"]
        MED["MedGemma P4 brief"]
        GRAG["Neo4j 5 Hybrid GraphRAG"]
        CARE["care_coordination<br/>bandit / drift / nudges / draft appointments"]
        INGEST --> CONSENT --> PROMPTS --> MED
        PROMPTS --> GRAG
        MED --> CARE
        GRAG --> CARE
    end

    subgraph Research["Phase 2 Research Track (isolated)"]
        SEMG["semg_gate.py<br/>ATTENDED_DAYTIME + out-of-bed only"]
        CSI["csi_anchor.py<br/>pillow/wristband-anchored CSI denoise"]
    end

    GATE -->|"hourly/daily P4 batch"| INGEST
    CARE -->|"bounded T_i,95 proposal<br/>human-confirmed + policy_hash"| GATE

    classDef fast fill:#ffd6d6,stroke:#b00
    classDef slow fill:#d6eaff,stroke:#08c
    classDef research fill:#fff7d6,stroke:#b80
    class GATE,LSG,GSM fast
    class INGEST,CONSENT,PROMPTS,MED,GRAG,CARE slow
    class SEMG,CSI research
```

## Bounded feedback (anti-reward-hacking)

- `services/gateway_stage1/reward_clamp.py` accepts only caregiver-confirmed
  `T_i,95` proposals carrying the active `SAFETY_POLICY_HASH` and hard-clamps
  values to `[8, 120]` minutes.
- `services/care_coordination/bandit_p4.py` tunes digest timing/language/UX only.
  It raises `BanditScopeError` for any `P1`/`P2` scope or disallowed action.

## P2_CHECK bedside voice contract

`services/care_coordination/bedside_voice_state.py` bounds the two-way Bangla
question and escalates to `P1` automatically when the local reply window elapses.
Helpful replies (`BATHROOM`, `WATER`, `FINE`) resolve the check as `P2_CHECK`;
a `HELP` reply escalates immediately.
