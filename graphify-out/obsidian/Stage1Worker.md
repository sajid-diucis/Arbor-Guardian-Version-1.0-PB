---
source_file: "services/gateway_stage1/stage1_worker.py"
type: "code"
community: "Stage 1 Policy & Worker"
location: "L17"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Stage_1_Policy__Worker
---

# Stage1Worker

## Connections
- [[dot-__init__()_15]] - `method` [EXTRACTED]
- [[dot-_dispatch()]] - `method` [EXTRACTED]
- [[dot-_heartbeat_monitor()]] - `method` [EXTRACTED]
- [[dot-battery_advisory()]] - `method` [EXTRACTED]
- [[dot-check_deadman()]] - `method` [EXTRACTED]
- [[dot-envelope()]] - `method` [EXTRACTED]
- [[dot-on_telemetry()]] - `method` [EXTRACTED]
- [[dot-record_heartbeat()]] - `method` [EXTRACTED]
- [[dot-run()_1]] - `method` [EXTRACTED]
- [[AlertDetail]] - `uses` [INFERRED]
- [[GatewayState]] - `uses` [INFERRED]
- [[MQTT Stage 1 worker with a 60s heartbeat dead-man's switch (180s to advisory).]] - `rationale_for` [EXTRACTED]
- [[PolicyEngine]] - `uses` [INFERRED]
- [[main()_1]] - `calls` [EXTRACTED]
- [[stage1_worker.py]] - `contains` [EXTRACTED]
- [[test_180s_missed_heartbeat_triggers_hub_offline()]] - `uses` [INFERRED]

#graphify/code #graphify/EXTRACTED #community/Stage_1_Policy__Worker