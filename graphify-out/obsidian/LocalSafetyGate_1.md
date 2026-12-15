---
source_file: "services/gateway_safety_gate/local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L50"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# LocalSafetyGate

## Connections
- [[dot-__init__()_10]] - `method` [EXTRACTED]
- [[dot-_gsm_poll_loop()]] - `method` [EXTRACTED]
- [[dot-_post_fast_track()]] - `method` [EXTRACTED]
- [[dot-_publish_wav()]] - `method` [EXTRACTED]
- [[dot-_wan_recovery_loop()]] - `method` [EXTRACTED]
- [[dot-handle_ack()]] - `method` [EXTRACTED]
- [[dot-handle_envelope()]] - `method` [EXTRACTED]
- [[dot-run()]] - `method` [EXTRACTED]
- [[dot-wan_recovery_once()]] - `method` [EXTRACTED]
- [[ECDSASigner]] - `uses` [INFERRED]
- [[GSMFailoverService]] - `uses` [INFERRED]
- [[WalOutbox]] - `uses` [INFERRED]
- [[build_gate()]] - `calls` [EXTRACTED]
- [[local_safety_gate.py]] - `contains` [EXTRACTED]
- [[test_cloud_stall_triggers_gsm_and_marks_offline()]] - `uses` [INFERRED]
- [[test_http_202_fast_suppresses_gsm()]] - `uses` [INFERRED]
- [[test_policy_hash_mismatch_fails_closed()]] - `uses` [INFERRED]
- [[test_wan_recovery_syncs_offline_dispatched_cleanly()]] - `uses` [INFERRED]
- [[test_wav_published_before_cloud_call_finishes()]] - `uses` [INFERRED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover