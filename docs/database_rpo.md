# PostgreSQL 16 SSOT, TimescaleDB, pgvector & RPO ≤ 5 min

`postgres` is the Arbor Guardian single source of truth (SSOT) for device registry, patient consent,
safety incidents, telemetry epochs, caregiver roster, the `event_ledger`, and the crypto-shredding
audit tables (`patient_dek` + `safety_gate_audit`). Schema is bootstrapped idempotently from
`db/init/*.sql` on first container start.

## Extensions

`db/init/000_extensions.sql` enables:

- `timescaledb` — hypertables for time-series telemetry and the append-only `event_ledger`.
- `vector` (pgvector) — future embedding storage for AI track milestones; enabled now so the SSOT
  never needs a breaking migration later.

## Bootstrap schema

- `db/init/001_schema.sql` — `device_registry`, `patient_consent`, `safety_incidents`,
  `telemetry_epochs`, `caregiver_roster`, `event_ledger`
  (`create_hypertable('event_ledger', 'recorded_at')`), unique `event_id` enforced.
- `db/init/002_safety_gate_audit.sql` — `patient_dek` (per-patient DEK, `dek_ciphertext BYTEA`) and
  `safety_gate_audit` (immutable encrypted subject ledger referencing `dek_id`). The WORM row is
  never mutated; erasure destroys only the DEK (see `services/crypto_shredding.py`).

## WAL archiving & RPO ≤ 5 min

TimescaleDB relies on PostgreSQL WAL streaming. To hit the ≤5-minute RPO target in production, turn
on WAL archiving so a base backup plus archived WAL can restore to any point within 5 minutes:

```sql
ALTER SYSTEM SET wal_level = replica;
ALTER SYSTEM SET archive_mode = on;
ALTER SYSTEM SET archive_command = 'test ! -f /var/lib/postgresql/wal_archive/%f && cp %p /var/lib/postgresql/wal_archive/%f';
ALTER SYSTEM SET archive_timeout = 300;       -- force a WAL switch at least every 5 min
ALTER SYSTEM SET checkpoint_timeout = 300;    -- align checkpoint frequency with archive_timeout
SELECT pg_reload_conf();
```

If using pgBackRest instead of a shell `archive_command`, set `archive_command` to the pgBackRest
`archive-push` wrapper and keep `archive_timeout = 300`. A scheduled `pg_basebackup` or pgBackRest
full backup should run daily, and archived WAL must be retained long enough to cover two consecutive
backups (minimum 1 day for a 5-minute RPO with daily backups).

## Crypto-shredding invariants

- Every patient gets a **distinct** 32-byte DEK (`patient_dek.dek_id`, `dek_ciphertext`).
- `safety_gate_audit.subject_enc` stores identifiers encrypted under that DEK.
- The DEK itself is wrapped by the master key `SAFETY_GATE_DEK_KEY` (Fernet/AES-128-CBC-HMAC).
- Deleting the `patient_dek` row (erasure) makes every `safety_gate_audit.subject_enc` for that
  patient permanently unreadable **without mutating** the 7-year WORM ledger.
- Key rotation is a single-transaction re-encrypt: generate new DEK, update `patient_dek`, then
  re-encrypt each `safety_gate_audit` row for the patient.

## Failure / restore notes

- `synchronous=FULL` SQLite WAL on the gateway outbox is distinct from PostgreSQL WAL; gateway local
  records survive power loss locally before cloud sync.
- Restore drills should verify `pg_wal` replay plus latest base backup recover within the 5-minute
  RPO window.
