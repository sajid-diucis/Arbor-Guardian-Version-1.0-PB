---
source_file: "services/gateway_stage1/policy_engine.py"
type: "code"
community: "Stage 1 Policy & Worker"
location: "L65"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Stage_1_Policy__Worker
---

# PolicyEngine

## Connections
- [[dot-__init__()_14]] - `method` [EXTRACTED]
- [[dot-__init__()_15]] - `calls` [EXTRACTED]
- [[dot-_heat_alert()]] - `method` [EXTRACTED]
- [[dot-_p1_alert()]] - `method` [EXTRACTED]
- [[dot-_p2_alert()]] - `method` [EXTRACTED]
- [[dot-_p2_check()]] - `method` [EXTRACTED]
- [[dot-classify()_1]] - `method` [EXTRACTED]
- [[dot-rolling_t_i95()]] - `method` [EXTRACTED]
- [[dot-update_t_i95()]] - `method` [EXTRACTED]
- [[Stage1Worker]] - `uses` [INFERRED]
- [[Strict precedence P1  P2  P4  P3 with P1P2 never rate-limited or suppressed.]] - `rationale_for` [EXTRACTED]
- [[policy_engine.py]] - `contains` [EXTRACTED]
- [[stage1_worker.py]] - `imports` [EXTRACTED]
- [[test_dhaka_heat_tiers_suppress_calls_and_rate_limit_high()]] - `uses` [INFERRED]
- [[test_emg_never_classified_outside_attended_daytime()]] - `uses` [INFERRED]
- [[test_p1_overrides_p3_p4_simultaneously()]] - `uses` [INFERRED]
- [[test_t_i95_triggers_p2_check_then_p1_escalation()]] - `uses` [INFERRED]

#graphify/code #graphify/EXTRACTED #community/Stage_1_Policy__Worker