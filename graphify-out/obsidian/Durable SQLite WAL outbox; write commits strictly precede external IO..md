---
source_file: "services/gateway_safety_gate/wal_outbox.py"
type: "rationale"
community: "Gateway Safety Gate & GSM Failover"
location: "L31"
tags:
  - graphify/rationale
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# Durable SQLite WAL outbox; write commits strictly precede external I/O.

## Connections
- [[WalOutbox]] - `rationale_for` [EXTRACTED]

#graphify/rationale #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover