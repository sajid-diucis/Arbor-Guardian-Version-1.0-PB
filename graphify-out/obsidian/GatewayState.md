---
source_file: "services/gateway_stage1/policy_engine.py"
type: "code"
community: "Stage 1 Policy & Worker"
location: "L42"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Stage_1_Policy__Worker
---

# GatewayState

## Connections
- [[dot-_heat_alert()]] - `references` [EXTRACTED]
- [[dot-_p1_alert()]] - `references` [EXTRACTED]
- [[dot-_p2_alert()]] - `references` [EXTRACTED]
- [[dot-_p2_check()]] - `references` [EXTRACTED]
- [[dot-classify()_1]] - `references` [EXTRACTED]
- [[dot-on_telemetry()]] - `calls` [EXTRACTED]
- [[Stage1Worker]] - `uses` [INFERRED]
- [[policy_engine.py]] - `contains` [EXTRACTED]
- [[stage1_worker.py]] - `imports` [EXTRACTED]
- [[test_dhaka_heat_tiers_suppress_calls_and_rate_limit_high()]] - `uses` [INFERRED]
- [[test_emg_never_classified_outside_attended_daytime()]] - `uses` [INFERRED]
- [[test_p1_overrides_p3_p4_simultaneously()]] - `uses` [INFERRED]
- [[test_t_i95_triggers_p2_check_then_p1_escalation()]] - `uses` [INFERRED]

#graphify/code #graphify/EXTRACTED #community/Stage_1_Policy__Worker