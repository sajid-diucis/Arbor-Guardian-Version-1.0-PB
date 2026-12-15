---
source_file: "app/precedence.py"
type: "code"
community: "Telemetry & Severity Models"
location: "L18"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Telemetry__Severity_Models
---

# gate_allowed()

## Connections
- [[Enforce P1  P2  P4  P3 while keeping P1P2 immune to all suppression.]] - `rationale_for` [EXTRACTED]
- [[TelemetryEvent]] - `uses` [INFERRED]
- [[is_critical()]] - `calls` [EXTRACTED]
- [[precedence.py]] - `contains` [EXTRACTED]
- [[test_consent.py]] - `imports` [EXTRACTED]
- [[test_critical_bypasses_opt_out()]] - `calls` [EXTRACTED]
- [[test_critical_never_suppressed()]] - `calls` [EXTRACTED]
- [[test_noncritical_suppressible()]] - `calls` [EXTRACTED]
- [[test_precedence.py]] - `imports` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Telemetry__Severity_Models