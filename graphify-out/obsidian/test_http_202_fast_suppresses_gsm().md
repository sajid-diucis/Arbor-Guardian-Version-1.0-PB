---
source_file: "tests/test_local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L91"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# test_http_202_fast_suppresses_gsm()

## Connections
- [[GSMFailoverService]] - `uses` [INFERRED]
- [[LocalSafetyGate_1]] - `uses` [INFERRED]
- [[MockGSMDriver]] - `uses` [INFERRED]
- [[WalOutbox]] - `uses` [INFERRED]
- [[asyncio_2]] - `references` [EXTRACTED]
- [[base_payload()]] - `calls` [EXTRACTED]
- [[fast_handler()]] - `indirect_call` [INFERRED]
- [[httpx_1]] - `calls` [EXTRACTED]
- [[make_signer()]] - `calls` [EXTRACTED]
- [[test_local_safety_gate.py]] - `contains` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover