---
source_file: "services/gateway_safety_gate/gsm_failover.py"
type: "rationale"
community: "GSM Modem Driver"
location: "L50"
tags:
  - graphify/rationale
  - graphify/EXTRACTED
  - community/GSM_Modem_Driver
---

# SIM7600 via the `gammu` CLI; voice DTMF is never used for ACK.

## Connections
- [[GammuSIM7600Driver]] - `rationale_for` [EXTRACTED]

#graphify/rationale #graphify/EXTRACTED #community/GSM_Modem_Driver