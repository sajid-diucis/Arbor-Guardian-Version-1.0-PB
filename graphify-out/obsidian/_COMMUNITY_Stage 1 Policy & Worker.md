---
type: community
cohesion: 0.11
members: 42
---

# Stage 1 Policy & Worker

**Cohesion:** 0.11 - loosely connected
**Members:** 42 nodes

## Members
- [[dot-__init__()_14]] - code - services/gateway_stage1/policy_engine.py
- [[dot-__init__()_15]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-_dispatch()]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-_heartbeat_monitor()]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-_heat_alert()]] - code - services/gateway_stage1/policy_engine.py
- [[dot-_p1_alert()]] - code - services/gateway_stage1/policy_engine.py
- [[dot-_p2_alert()]] - code - services/gateway_stage1/policy_engine.py
- [[dot-_p2_check()]] - code - services/gateway_stage1/policy_engine.py
- [[dot-battery_advisory()]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-check_deadman()]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-classify()_1]] - code - services/gateway_stage1/policy_engine.py
- [[dot-envelope()]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-on_telemetry()]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-record_heartbeat()]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-rolling_t_i95()]] - code - services/gateway_stage1/policy_engine.py
- [[dot-run()_1]] - code - services/gateway_stage1/stage1_worker.py
- [[dot-update_t_i95()]] - code - services/gateway_stage1/policy_engine.py
- [[AlertDetail]] - code - services/gateway_stage1/policy_engine.py
- [[Any_5]] - code
- [[Client]] - code
- [[GatewayState]] - code - services/gateway_stage1/policy_engine.py
- [[MQTT Stage 1 worker with a 60s heartbeat dead-man's switch (180s to advisory).]] - rationale - services/gateway_stage1/stage1_worker.py
- [[PolicyEngine]] - code - services/gateway_stage1/policy_engine.py
- [[Stage1Worker]] - code - services/gateway_stage1/stage1_worker.py
- [[Strict precedence P1  P2  P4  P3 with P1P2 never rate-limited or suppressed.]] - rationale - services/gateway_stage1/policy_engine.py
- [[base_covariates()]] - code - tests/test_gateway_stage1.py
- [[datetime_1]] - code
- [[main()_1]] - code - services/gateway_stage1/stage1_worker.py
- [[numpy]] - concept
- [[policy_engine.py]] - code - services/gateway_stage1/policy_engine.py
- [[pytest]] - concept
- [[stage1_worker.py]] - code - services/gateway_stage1/stage1_worker.py
- [[steadman_heat_index_c()]] - code - services/gateway_stage1/policy_engine.py
- [[test_180s_missed_heartbeat_triggers_hub_offline()]] - code - tests/test_gateway_stage1.py
- [[test_consent_rejects_slow_revocation()]] - code - tests/test_consent.py
- [[test_dhaka_heat_tiers_suppress_calls_and_rate_limit_high()]] - code - tests/test_gateway_stage1.py
- [[test_emg_never_classified_outside_attended_daytime()]] - code - tests/test_gateway_stage1.py
- [[test_gateway_stage1.py]] - code - tests/test_gateway_stage1.py
- [[test_masked_ar1_prevents_multi_hour_masking()]] - code - tests/test_gateway_stage1.py
- [[test_nightly_cusum_fires_p4_at_threshold()]] - code - tests/test_gateway_stage1.py
- [[test_p1_overrides_p3_p4_simultaneously()]] - code - tests/test_gateway_stage1.py
- [[test_t_i95_triggers_p2_check_then_p1_escalation()]] - code - tests/test_gateway_stage1.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/Stage_1_Policy__Worker
SORT file.name ASC
```

## Connections to other communities
- 10 edges to [[_COMMUNITY_Gateway Safety Gate & GSM Failover]]
- 6 edges to [[_COMMUNITY_Stage 1 Bayesian Model]]
- 5 edges to [[_COMMUNITY_Telemetry & Severity Models]]
- 2 edges to [[_COMMUNITY_API & Wellness LLM Path]]
- 2 edges to [[_COMMUNITY_Policy Engine & Hash]]
- 1 edge to [[_COMMUNITY_Consent Management]]
- 1 edge to [[_COMMUNITY_WORM Audit Log]]

## Top bridge nodes
- [[test_gateway_stage1.py]] - degree 16, connects to 4 communities
- [[pytest]] - degree 13, connects to 4 communities
- [[policy_engine.py]] - degree 10, connects to 2 communities
- [[test_consent_rejects_slow_revocation()]] - degree 3, connects to 2 communities
- [[stage1_worker.py]] - degree 13, connects to 1 community