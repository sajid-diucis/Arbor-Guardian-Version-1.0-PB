---
source_file: "tests/test_local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L162"
tags:
  - graphify/code
  - graphify/INFERRED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# test_wan_recovery_syncs_offline_dispatched_cleanly()

## Connections
- [[GSMFailoverService]] - `uses` [INFERRED]
- [[LocalSafetyGate_1]] - `uses` [INFERRED]
- [[MockGSMDriver]] - `uses` [INFERRED]
- [[WalOutbox]] - `uses` [INFERRED]
- [[asyncio_2]] - `references` [EXTRACTED]
- [[canonical_json()]] - `calls` [INFERRED]
- [[capture_handler()]] - `indirect_call` [INFERRED]
- [[httpx_1]] - `calls` [EXTRACTED]
- [[make_signer()]] - `calls` [EXTRACTED]
- [[sign_payload()]] - `calls` [INFERRED]
- [[test_local_safety_gate.py]] - `contains` [EXTRACTED]
- [[uuid]] - `calls` [EXTRACTED]

#graphify/code #graphify/INFERRED #community/Gateway_Safety_Gate__GSM_Failover