---
source_file: "tests/test_local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L26"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# make_signer()

## Connections
- [[LocalPEMSigner]] - `uses` [INFERRED]
- [[test_cloud_stall_triggers_gsm_and_marks_offline()]] - `calls` [EXTRACTED]
- [[test_http_202_fast_suppresses_gsm()]] - `calls` [EXTRACTED]
- [[test_local_safety_gate.py]] - `contains` [EXTRACTED]
- [[test_policy_hash_mismatch_fails_closed()]] - `calls` [EXTRACTED]
- [[test_wan_recovery_syncs_offline_dispatched_cleanly()]] - `calls` [EXTRACTED]
- [[test_wav_published_before_cloud_call_finishes()]] - `calls` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover