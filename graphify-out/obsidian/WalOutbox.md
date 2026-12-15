---
source_file: "services/gateway_safety_gate/wal_outbox.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L30"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# WalOutbox

## Connections
- [[dot-__init__()_10]] - `references` [EXTRACTED]
- [[dot-__init__()_11]] - `method` [EXTRACTED]
- [[dot-_configure()]] - `method` [EXTRACTED]
- [[dot-get()_1]] - `method` [EXTRACTED]
- [[dot-insert()]] - `method` [EXTRACTED]
- [[dot-list_pending_gsm()]] - `method` [EXTRACTED]
- [[dot-list_unsynced()]] - `method` [EXTRACTED]
- [[dot-mark_ack_status()]] - `method` [EXTRACTED]
- [[dot-mark_cloud_acked()]] - `method` [EXTRACTED]
- [[dot-mark_offline_dispatched()]] - `method` [EXTRACTED]
- [[dot-mark_synced()]] - `method` [EXTRACTED]
- [[Durable SQLite WAL outbox; write commits strictly precede external IO.]] - `rationale_for` [EXTRACTED]
- [[LocalSafetyGate_1]] - `uses` [INFERRED]
- [[build_gate()]] - `calls` [EXTRACTED]
- [[local_safety_gate.py]] - `imports` [EXTRACTED]
- [[test_cloud_stall_triggers_gsm_and_marks_offline()]] - `uses` [INFERRED]
- [[test_http_202_fast_suppresses_gsm()]] - `uses` [INFERRED]
- [[test_policy_hash_mismatch_fails_closed()]] - `uses` [INFERRED]
- [[test_wan_recovery_syncs_offline_dispatched_cleanly()]] - `uses` [INFERRED]
- [[test_wav_published_before_cloud_call_finishes()]] - `uses` [INFERRED]
- [[wal_outbox.py]] - `contains` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover