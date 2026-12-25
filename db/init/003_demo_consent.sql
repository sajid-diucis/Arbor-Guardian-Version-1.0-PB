INSERT INTO patient_consent (patient_id, consent_status)
VALUES ('p1', 'ACTIVE')
ON CONFLICT (patient_id) DO NOTHING;
