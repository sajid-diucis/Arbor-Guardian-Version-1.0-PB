# ARBOR GUARDIAN v3.6 — GLOBAL AI CODING CONSTITUTION

## SYSTEM IDENTITY & CLASSIFICATION
- Product: Arbor Guardian v3.6 — Non-Diagnostic General Wellness & Personal Emergency Response System (PERS), Years 1-3.
- Hard Regulatory Invariant: NEVER output clinical diagnoses, prescriptions, or medical treatment advice. All AI summaries must carry EU AI Act Art. 50 disclosure labels and respect Bangladesh PDPA 2026 (`PROFILING_OPT_OUT`, live <=30s consent revocation).

## NON-NEGOTIABLE ARCHITECTURAL INVARIANTS (FAIL CLOSED ON VIOLATION)
1. ZERO-LLM CRITICAL PATH: P1 and P2 acute events MUST NEVER touch LangGraph, vLLM, or any LLM.
2. ZERO RAW BIOMETRICS OFF-DEVICE: Raw PCM audio (purged <1.5s in MCU SRAM), MFCCs, and raw facial sEMG biopotentials MUST NEVER leave edge hardware or enter logs/databases.
3. ATTENDED-ONLY FACIAL sEMG: Strip/ignore all `emg_*` fields unless `session_mode == "ATTENDED_DAYTIME"` AND `bed_present == false`.
4. EXPLICIT NOCTURNAL BATHROOM BOUNDARY: Daytime wristband sleeps (<5 uA) when `bed_present == true`; night bathroom safety relies solely on bed-exit timer T_{i,95}, acoustic events, and bedside voice check. Never assume nocturnal wearable telemetry.
5. STRICT PRECEDENCE: P1 > P2 > P4 > P3. P1 and P2 can NEVER be rate-limited, suppressed by `privacy_paused`, or blocked by `PROFILING_OPT_OUT`.
6. DUAL-GATE POLICY PARITY: Local Safety Gate and Cloud Safety Gate MUST enforce identical `SAFETY_POLICY_HASH` and ECDSA P-256 verification.
7. NO DUPLICATE FAILOVER CALLS: Gateway >2.0s WAN timeout sets `offline_dispatched=true`; Cloud MUST log WORM audit and suppress duplicate Twilio/SMS dialing on sync.

## CODE OUTPUT CONTRACT
- Zero placeholders: every file is 100% runnable, no `# TODO` or truncated stubs.
- Python 3.12 strict type hints (CI enforces 3.12), Pydantic v2, async I/O (asyncpg, redis.asyncio, aiomqtt, httpx).
- Single-responsibility modules; comments only for safety invariants and non-obvious math.

## WORKFLOW
- After every completed task or prompt in this repository, commit the changes and push to `origin main`.
