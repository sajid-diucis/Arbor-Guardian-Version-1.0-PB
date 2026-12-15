# Arbor Guardian v3.6

Non-Diagnostic General Wellness & Personal Emergency Response System (PERS), Years 1-3.

Arbor Guardian ingests edge telemetry (wristband, bed-exit timer, acoustic, bedside voice), classifies
events under strict severity precedence (`P1 > P2 > P4 > P3`), and routes them through dual Safety Gates
(local + cloud) that must agree on `SAFETY_POLICY_HASH` and an ECDSA P-256 signature. P1/P2 acute events
never touch an LLM; raw biometrics never leave the device; AI-generated wellness summaries carry EU AI Act
Art. 50 labels; Bangladesh PDPA 2026 consent (including `PROFILING_OPT_OUT` and live <=30s revocation) is
enforced for non-critical processing only.

## Layout
- `app/main.py` — FastAPI entrypoint (ingest, evaluate, cloud sync, summarize, consent).
- `app/policy.py` — canonical safety policy hash + ECDSA P-256 sign/verify; dual-gate parity.
- `app/local_gate.py` — Local Safety Gate + 2.0s WAN-timeout failover.
- `app/cloud_gate.py` — Cloud Safety Gate + WORM audit + duplicate-dial suppression.
- `app/biometric_guard.py` — off-device biometric redaction (raw PCM, MFCC, attended-only `emg_*`).
- `app/consent.py` — PDPA 2026 consent registry with live revocation.
- `app/llm.py` — P3/P4-only wellness summaries with Art. 50 labeling (guards the critical path).
- `scripts/generate_policy_keys.py` — generate `SAFETY_POLICY_HASH` + ECDSA P-256 signature for wiring gates.

## Quickstart (local)
```sh
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
python scripts/generate_policy_keys.py > .env
uvicorn app.main:app --reload --port 8000
```

## Quickstart (Docker)
```sh
python scripts/generate_policy_keys.py > .env
docker compose up --build
```

## Endpoints
- `GET /health`
- `POST /v3/events/evaluate`
- `POST /v3/cloud/sync`
- `POST /v3/summarize`
- `POST /v3/consent/grant`
- `POST /v3/consent/revoke`
- `GET /v3/consent/{user_id}`

## Tests
```sh
pytest -q
```

## Safety invariants enforced in code
- P1/P2 bypass rate limits, `privacy_paused`, and `PROFILING_OPT_OUT` (`app/precedence.py`).
- Raw PCM / MFCC / spectrogram always redacted; `emg_*` kept only for `ATTENDED_DAYTIME` with `bed_present == false` (`app/biometric_guard.py`).
- Both gates load the identical hashed + ECDSA-verified policy (`app/policy.py`); violation raises fail-closed.
- Gateway WAN timeout >2.0s sets `offline_dispatched=true`; cloud logs WORM audit and never re-dials (`app/local_gate.py`, `app/cloud_gate.py`, `app/audit.py`).
- LLM summarizer refuses P1/P2 with `CriticalPathViolation` and labels P3/P4 output with Art. 50 (`app/llm.py`).
