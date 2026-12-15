---
source_file: "services/gateway_safety_gate/gsm_failover.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L31"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# MockGSMDriver

## Connections
- [[dot-__init__()_8]] - `method` [EXTRACTED]
- [[dot-place_voice_call()_1]] - `method` [EXTRACTED]
- [[dot-poll_inbound_sms()_1]] - `method` [EXTRACTED]
- [[dot-send_sms()_1]] - `method` [EXTRACTED]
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