---
source_file: "app/biometric_guard.py"
type: "code"
community: "Telemetry & Severity Models"
location: "L28"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Telemetry__Severity_Models
---

# sanitize()

## Connections
- [[dot-classify()]] - `calls` [EXTRACTED]
- [[Return (sanitized_event, redacted) with raw biometrics removed off-device.]] - `rationale_for` [EXTRACTED]
- [[TelemetryEvent]] - `uses` [INFERRED]
- [[_emg_allowed()]] - `calls` [EXTRACTED]
- [[_scrub_fields()]] - `calls` [EXTRACTED]
- [[biometric_guard.py]] - `contains` [EXTRACTED]
- [[local_gate.py]] - `imports` [EXTRACTED]
- [[test_biometric_guard.py]] - `imports` [EXTRACTED]
- [[test_emg_allowed_only_attended_daytime_bed_absent()]] - `calls` [EXTRACTED]
- [[test_emg_redacted_when_bed_present_even_daytime()]] - `calls` [EXTRACTED]
- [[test_raw_acoustic_always_redacted()]] - `calls` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Telemetry__Severity_Models