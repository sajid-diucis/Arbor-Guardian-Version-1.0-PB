CREATE TABLE IF NOT EXISTS patient_dek (
    patient_id TEXT PRIMARY KEY,
    dek_id TEXT NOT NULL,
    dek_ciphertext BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS safety_gate_audit (
    audit_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    dek_id TEXT NOT NULL,
    subject_enc BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
