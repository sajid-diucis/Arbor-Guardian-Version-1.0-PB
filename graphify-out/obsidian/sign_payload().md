---
source_file: "services/gateway_safety_gate/crypto_signer.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L71"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# sign_payload()

## Connections
- [[dot-handle_envelope()]] - `calls` [EXTRACTED]
- [[dot-sign_digest()]] - `calls` [INFERRED]
- [[dot-wan_recovery_once()]] - `calls` [EXTRACTED]
- [[Any_1]] - `references` [EXTRACTED]
- [[ECDSASigner]] - `references` [EXTRACTED]
- [[base64]] - `calls` [EXTRACTED]
- [[canonical_json()]] - `calls` [EXTRACTED]
- [[crypto_signer.py]] - `contains` [EXTRACTED]
- [[hashlib]] - `calls` [EXTRACTED]
- [[local_safety_gate.py]] - `imports` [EXTRACTED]
- [[test_wan_recovery_syncs_offline_dispatched_cleanly()]] - `calls` [INFERRED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover