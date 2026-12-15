---
source_file: "tests/conftest.py"
type: "code"
community: "Telemetry & Severity Models"
location: "L27"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Telemetry__Severity_Models
---

# make_event()

## Connections
- [[SessionMode]] - `uses` [INFERRED]
- [[Severity]] - `uses` [INFERRED]
- [[TelemetryEvent]] - `calls` [EXTRACTED]
- [[conftest.py]] - `contains` [EXTRACTED]
- [[test_biometric_guard.py]] - `imports` [EXTRACTED]
- [[test_cloud_suppresses_offline_failover_duplicate()]] - `calls` [EXTRACTED]
- [[test_consent.py]] - `imports` [EXTRACTED]
- [[test_critical_bypasses_opt_out()]] - `calls` [EXTRACTED]
- [[test_critical_never_suppressed()]] - `calls` [EXTRACTED]
- [[test_dispatcher_deduplicates_same_event()]] - `calls` [EXTRACTED]
- [[test_emg_allowed_only_attended_daytime_bed_absent()]] - `calls` [EXTRACTED]
- [[test_emg_redacted_when_bed_present_even_daytime()]] - `calls` [EXTRACTED]
- [[test_failover.py]] - `imports` [EXTRACTED]
- [[test_llm.py]] - `imports` [EXTRACTED]
- [[test_llm_labels_noncritical_summary()]] - `calls` [EXTRACTED]
- [[test_llm_refuses_critical_path()]] - `calls` [EXTRACTED]
- [[test_noncritical_suppressible()]] - `calls` [EXTRACTED]
- [[test_precedence.py]] - `imports` [EXTRACTED]
- [[test_raw_acoustic_always_redacted()]] - `calls` [EXTRACTED]
- [[test_wan_timeout_sets_offline_dispatched()]] - `calls` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Telemetry__Severity_Models