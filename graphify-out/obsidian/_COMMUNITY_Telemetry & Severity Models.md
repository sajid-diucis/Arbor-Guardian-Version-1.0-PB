---
type: community
cohesion: 0.10
members: 59
---

# Telemetry & Severity Models

**Cohesion:** 0.10 - loosely connected
**Members:** 59 nodes

## Members
- [[dot-__init__()]] - code - app/alerting.py
- [[dot-__init__()_2]] - code - app/cloud_gate.py
- [[dot-__init__()_4]] - code - app/local_gate.py
- [[dot-_enabled()]] - code - app/alerting.py
- [[dot-_place_call()]] - code - app/alerting.py
- [[dot-classify()]] - code - app/local_gate.py
- [[dot-dispatch()]] - code - app/alerting.py
- [[dot-dispatch_to_cloud()]] - code - app/local_gate.py
- [[dot-normalize_severity()]] - code - app/models.py
- [[dot-on_sync()]] - code - app/cloud_gate.py
- [[AlertDispatcher]] - code - app/alerting.py
- [[BaseModel_1]] - code
- [[Cloud Safety Gate re-verifies dual-gate policy, WORM-audits, suppresses…]] - rationale - app/cloud_gate.py
- [[CloudReceipt]] - code - app/models.py
- [[CloudSafetyGate]] - code - app/cloud_gate.py
- [[Enforce P1  P2  P4  P3 while keeping P1P2 immune to all suppression.]] - rationale - app/precedence.py
- [[Enum]] - code
- [[Local Safety Gate zero-LLM classification plus gateway-side WAN failover.]] - rationale - app/local_gate.py
- [[LocalSafetyGate]] - code - app/local_gate.py
- [[Return (sanitized_event, redacted) with raw biometrics removed off-device.]] - rationale - app/biometric_guard.py
- [[SafetyDecision]] - code - app/models.py
- [[SessionMode]] - code - app/models.py
- [[Severity]] - code - app/models.py
- [[TelemetryEvent]] - code - app/models.py
- [[TwilioSMS failover dispatching with duplicate-call suppression.]] - rationale - app/alerting.py
- [[_emg_allowed()]] - code - app/biometric_guard.py
- [[_scrub_fields()]] - code - app/biometric_guard.py
- [[alerting.py]] - code - app/alerting.py
- [[asyncio]] - code
- [[biometric_guard.py]] - code - app/biometric_guard.py
- [[cloud_gate.py]] - code - app/cloud_gate.py
- [[conftest.py]] - code - tests/conftest.py
- [[copy]] - concept
- [[datetime_2]] - concept
- [[field_validator]] - code
- [[gate_allowed()]] - code - app/precedence.py
- [[is_critical()]] - code - app/precedence.py
- [[local_gate.py]] - code - app/local_gate.py
- [[make_event()]] - code - tests/conftest.py
- [[models.py]] - code - app/models.py
- [[precedence.py]] - code - app/precedence.py
- [[sanitize()]] - code - app/biometric_guard.py
- [[severity_rank()]] - code - app/precedence.py
- [[str]] - code
- [[takes_priority()]] - code - app/precedence.py
- [[test_biometric_guard.py]] - code - tests/test_biometric_guard.py
- [[test_cloud_suppresses_offline_failover_duplicate()]] - code - tests/test_failover.py
- [[test_consent.py]] - code - tests/test_consent.py
- [[test_critical_bypasses_opt_out()]] - code - tests/test_consent.py
- [[test_critical_never_suppressed()]] - code - tests/test_precedence.py
- [[test_dispatcher_deduplicates_same_event()]] - code - tests/test_failover.py
- [[test_emg_allowed_only_attended_daytime_bed_absent()]] - code - tests/test_biometric_guard.py
- [[test_emg_redacted_when_bed_present_even_daytime()]] - code - tests/test_biometric_guard.py
- [[test_failover.py]] - code - tests/test_failover.py
- [[test_noncritical_suppressible()]] - code - tests/test_precedence.py
- [[test_precedence.py]] - code - tests/test_precedence.py
- [[test_precedence_order()]] - code - tests/test_precedence.py
- [[test_raw_acoustic_always_redacted()]] - code - tests/test_biometric_guard.py
- [[test_wan_timeout_sets_offline_dispatched()]] - code - tests/test_failover.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/Telemetry__Severity_Models
SORT file.name ASC
```

## Connections to other communities
- 27 edges to [[_COMMUNITY_API & Wellness LLM Path]]
- 22 edges to [[_COMMUNITY_Policy Engine & Hash]]
- 9 edges to [[_COMMUNITY_WORM Audit Log]]
- 7 edges to [[_COMMUNITY_Consent Management]]
- 5 edges to [[_COMMUNITY_Stage 1 Policy & Worker]]
- 4 edges to [[_COMMUNITY_Gateway Safety Gate & GSM Failover]]

## Top bridge nodes
- [[models.py]] - degree 24, connects to 3 communities
- [[conftest.py]] - degree 19, connects to 3 communities
- [[CloudSafetyGate]] - degree 13, connects to 3 communities
- [[cloud_gate.py]] - degree 12, connects to 3 communities
- [[local_gate.py]] - degree 11, connects to 3 communities