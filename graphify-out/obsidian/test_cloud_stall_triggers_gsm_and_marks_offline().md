---
source_file: "tests/test_local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L117"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# test_cloud_stall_triggers_gsm_and_marks_offline()

## Connections
- [[GSMFailoverService]] - `uses` [INFERRED]
- [[LocalSafetyGate_1]] - `uses` [INFERRED]
- [[MockGSMDriver]] - `uses` [INFERRED]
- [[WalOutbox]] - `uses` [INFERRED]
- [[asyncio_2]] - `references` [EXTRACTED]
- [[base_payload()]] - `calls` [EXTRACTED]
- [[httpx_1]] - `calls` [EXTRACTED]
- [[make_signer()]] - `calls` [EXTRACTED]
- [[stall_handler()]] - `indirect_call` [INFERRED]
- [[test_local_safety_gate.py]] - `contains` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover