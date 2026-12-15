---
source_file: "services/gateway_safety_gate/gsm_failover.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L91"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# GSMFailoverService

## Connections
- [[dot-__init__()_10]] - `references` [EXTRACTED]
- [[dot-_place_voice_calls()]] - `method` [EXTRACTED]
- [[dot-_send_alert_sms()]] - `method` [EXTRACTED]
- [[dot-ack()]] - `method` [EXTRACTED]
- [[dot-dispatch_offline()]] - `method` [EXTRACTED]
- [[dot-handle_inbound_sms()]] - `method` [EXTRACTED]
- [[dot-poll_inbound_once_for()]] - `method` [EXTRACTED]
- [[dot-redial()]] - `method` [EXTRACTED]
- [[LocalSafetyGate_1]] - `uses` [INFERRED]
- [[build_gate()]] - `calls` [EXTRACTED]
- [[gsm_failover.py]] - `contains` [EXTRACTED]
- [[local_safety_gate.py]] - `imports` [EXTRACTED]
- [[test_cloud_stall_triggers_gsm_and_marks_offline()]] - `uses` [INFERRED]
- [[test_http_202_fast_suppresses_gsm()]] - `uses` [INFERRED]
- [[test_inbound_sms_1_stops_redials()]] - `uses` [INFERRED]
- [[test_policy_hash_mismatch_fails_closed()]] - `uses` [INFERRED]
- [[test_wan_recovery_syncs_offline_dispatched_cleanly()]] - `uses` [INFERRED]
- [[test_wav_published_before_cloud_call_finishes()]] - `uses` [INFERRED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover