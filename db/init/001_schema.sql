CREATE TABLE IF NOT EXISTS device_registry (
    device_id TEXT PRIMARY KEY,
    public_key_pem TEXT NOT NULL,
    patient_id TEXT,
    tenant_id TEXT,
    telemetry_origin TEXT,
    enrolled_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS patient_consent (
    patient_id TEXT PRIMARY KEY,
    elder_consent_recorded_at TIMESTAMPTZ,
    guardian_cosign_recorded_at TIMESTAMPTZ,
    consent_status TEXT NOT NULL DEFAULT 'ACTIVE',
    profiling_opt_out BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS safety_incidents (
    incident_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    severity TEXT NOT NULL,
    policy_hash TEXT NOT NULL,
    offline_dispatched BOOLEAN NOT NULL DEFAULT FALSE,
    cloud_dispatched BOOLEAN NOT NULL DEFAULT FALSE,
    ack_status TEXT,
    acked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS telemetry_epochs (
    patient_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    epoch_ts TIMESTAMPTZ NOT NULL,
    restlessness DOUBLE PRECISION NOT NULL DEFAULT 0,
    temp_c DOUBLE PRECISION NOT NULL DEFAULT 0,
    t_i95_min DOUBLE PRECISION NOT NULL DEFAULT 15,
    seq_no BIGINT,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (device_id, epoch_ts)
);

CREATE TABLE IF NOT EXISTS caregiver_roster (
    patient_id TEXT NOT NULL,
    tier TEXT NOT NULL,
    responder_channel TEXT NOT NULL DEFAULT 'voice',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (patient_id, tier)
);

CREATE TABLE IF NOT EXISTS event_ledger (
    ledger_id BIGINT GENERATED ALWAYS AS IDENTITY NOT NULL,
    event_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    severity TEXT NOT NULL,
    payload JSONB NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (ledger_id, recorded_at),
    UNIQUE (event_id, recorded_at)
);

-- One event_id covers a whole episode. Every step of the episode is written
-- to incident_records, which is a normal table so each contact attempt and
-- reply has its own row.
CREATE TABLE IF NOT EXISTS incident_records (
    record_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS incident_records_event_idx ON incident_records (event_id);
CREATE INDEX IF NOT EXISTS incident_records_patient_idx ON incident_records (patient_id, occurred_at);

SELECT create_hypertable('event_ledger', 'recorded_at', if_not_exists => TRUE);
