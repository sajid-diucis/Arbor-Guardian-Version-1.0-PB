---
source_file: "app/models.py"
type: "code"
community: "Telemetry & Severity Models"
location: "L29"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Telemetry__Severity_Models
---

# TelemetryEvent

## Connections
- [[dot-_place_call()]] - `references` [EXTRACTED]
- [[dot-classify()]] - `references` [EXTRACTED]
- [[dot-dispatch()]] - `references` [EXTRACTED]
- [[dot-dispatch_to_cloud()]] - `references` [EXTRACTED]
- [[dot-normalize_severity()]] - `method` [EXTRACTED]
- [[dot-on_sync()]] - `references` [EXTRACTED]
- [[AlertDispatcher]] - `uses` [INFERRED]
- [[BaseModel_1]] - `inherits` [EXTRACTED]
- [[CloudSafetyGate]] - `uses` [INFERRED]
- [[LocalSafetyGate]] - `uses` [INFERRED]
- [[_emg_allowed()]] - `uses` [INFERRED]
- [[alerting.py]] - `imports` [EXTRACTED]
- [[biometric_guard.py]] - `imports` [EXTRACTED]
- [[cloud_gate.py]] - `imports` [EXTRACTED]
- [[cloud_sync()]] - `uses` [INFERRED]
- [[conftest.py]] - `imports` [EXTRACTED]
- [[evaluate_event()]] - `uses` [INFERRED]
- [[gate_allowed()]] - `uses` [INFERRED]
- [[llm.py]] - `imports` [EXTRACTED]
- [[local_gate.py]] - `imports` [EXTRACTED]
- [[main.py]] - `imports` [EXTRACTED]
- [[make_event()]] - `calls` [EXTRACTED]
- [[models.py]] - `contains` [EXTRACTED]
- [[precedence.py]] - `imports` [EXTRACTED]
- [[sanitize()]] - `uses` [INFERRED]
- [[summarize()]] - `calls` [EXTRACTED]
- [[summarize_wellness()]] - `uses` [INFERRED]

#graphify/code #graphify/EXTRACTED #community/Telemetry__Severity_Models