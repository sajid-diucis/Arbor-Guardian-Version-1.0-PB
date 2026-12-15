---
source_file: "tests/test_local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L57"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# test_wav_published_before_cloud_call_finishes()

## Connections
- [[GSMFailoverService]] - `uses` [INFERRED]
- [[LocalSafetyGate_1]] - `uses` [INFERRED]
- [[MockGSMDriver]] - `uses` [INFERRED]
- [[WalOutbox]] - `uses` [INFERRED]
- [[asyncio_2]] - `references` [EXTRACTED]
- [[base_payload()]] - `calls` [EXTRACTED]
- [[httpx_1]] - `calls` [EXTRACTED]
- [[make_signer()]] - `calls` [EXTRACTED]
- [[record_wav()]] - `indirect_call` [INFERRED]
- [[slow_capture()]] - `indirect_call` [INFERRED]
- [[test_local_safety_gate.py]] - `contains` [EXTRACTED]
- [[time]] - `calls` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover