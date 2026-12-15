---
source_file: "services/gateway_safety_gate/crypto_signer.py"
type: "code"
community: "Gateway Safety Gate & GSM Failover"
location: "L1"
tags:
  - graphify/code
  - graphify/EXTRACTED
  - community/Gateway_Safety_Gate__GSM_Failover
---

# crypto_signer.py

## Connections
- [[ATECC608BPKCS11Signer]] - `contains` [EXTRACTED]
- [[ECDSASigner]] - `contains` [EXTRACTED]
- [[LocalPEMSigner]] - `contains` [EXTRACTED]
- [[base64]] - `imports` [EXTRACTED]
- [[canonical_json()]] - `contains` [EXTRACTED]
- [[cryptography_hazmat_primitives]] - `imports_from` [EXTRACTED]
- [[cryptography_hazmat_primitives_asymmetric]] - `imports_from` [EXTRACTED]
- [[hashlib]] - `imports` [EXTRACTED]
- [[json]] - `imports` [EXTRACTED]
- [[local_safety_gate.py]] - `imports_from` [EXTRACTED]
- [[sign_payload()]] - `contains` [EXTRACTED]
- [[test_local_safety_gate.py]] - `imports_from` [EXTRACTED]
- [[typing]] - `imports_from` [EXTRACTED]

#graphify/code #graphify/EXTRACTED #community/Gateway_Safety_Gate__GSM_Failover