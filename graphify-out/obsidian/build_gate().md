---
source_file: "services/gateway_safety_gate/local_safety_gate.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L214"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# build_gate()

## Connections
- [[ECDSASigner]] - `uses` [INFERRED]
- [[GSMFailoverService]] - `calls` [EXTRACTED]
- [[GammuSIM7600Driver]] - `calls` [EXTRACTED]
- [[LocalPEMSigner]] - `calls` [EXTRACTED]
- [[LocalSafetyGate_1]] - `calls` [EXTRACTED]
- [[MockGSMDriver]] - `calls` [EXTRACTED]
- [[WalOutbox]] - `calls` [EXTRACTED]
- [[local_safety_gate.py]] - `contains` [EXTRACTED]
- [[main()]] - `calls` [EXTRACTED]
- [[os]] - `calls` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover