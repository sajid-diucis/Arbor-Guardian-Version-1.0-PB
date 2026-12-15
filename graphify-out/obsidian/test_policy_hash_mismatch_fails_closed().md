---
source_file: "tests/test_local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L209"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# test_policy_hash_mismatch_fails_closed()

## Connections
- [[GSMFailoverService]] - `uses` [INFERRED]
- [[LocalSafetyGate_1]] - `uses` [INFERRED]
- [[MockGSMDriver]] - `uses` [INFERRED]
- [[PolicyMismatchError]] - `uses` [INFERRED]
- [[WalOutbox]] - `uses` [INFERRED]
- [[asyncio_2]] - `references` [EXTRACTED]
- [[base_payload()]] - `calls` [EXTRACTED]
- [[fast_handler()]] - `indirect_call` [INFERRED]
- [[httpx_1]] - `calls` [EXTRACTED]
- [[make_signer()]] - `calls` [EXTRACTED]
- [[pytest]] - `calls` [EXTRACTED]
- [[test_local_safety_gate.py]] - `contains` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover