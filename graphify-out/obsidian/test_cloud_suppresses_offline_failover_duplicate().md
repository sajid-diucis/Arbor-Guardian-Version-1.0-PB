---
source_file: "tests/test_failover.py"
type: "code"
community: "Telemetry & Severity Models"
location: "L22"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Telemetry__Severity_Models
---

# test_cloud_suppresses_offline_failover_duplicate()

## Connections
- [[dot-on_sync()]] - `calls` [INFERRED]
- [[AlertDispatcher]] - `calls` [EXTRACTED]
- [[CloudSafetyGate]] - `calls` [EXTRACTED]
- [[Severity]] - `uses` [INFERRED]
- [[WormAuditLog]] - `calls` [EXTRACTED]
- [[asyncio]] - `references` [EXTRACTED]
- [[make_event()]] - `calls` [EXTRACTED]
- [[test_failover.py]] - `contains` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Telemetry__Severity_Models