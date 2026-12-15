---
type: community
cohesion: 0.16
members: 28
---

# Policy Engine & Hash

**Cohesion:** 0.16 - loosely connected
**Members:** 28 nodes

## Members
- [[dot-__init__()_5]] - code - app/policy.py
- [[dot-computed_hash()]] - code - app/policy.py
- [[dot-enforce()]] - code - app/policy.py
- [[dot-hash_parity_ok()]] - code - app/policy.py
- [[dot-signature_ok()]] - code - app/policy.py
- [[Dual-gate policy parity identical hash + ECDSA P-256 signature on both gates.]] - rationale - app/policy.py
- [[GatePolicy]] - code - app/policy.py
- [[GatePolicyError]] - code - app/policy.py
- [[RuntimeError_1]] - code
- [[canonical_policy_bytes()]] - code - app/policy.py
- [[compute_policy_hash()]] - code - app/policy.py
- [[cryptography_hazmat_primitives]] - concept
- [[cryptography_hazmat_primitives_asymmetric]] - concept
- [[cryptography_hazmat_primitives_serialization]] - concept
- [[fixture]] - code
- [[generate_keypair()]] - code - app/policy.py
- [[generate_policy_keys.py]] - code - scripts/generate_policy_keys.py
- [[lifespan()]] - code - app/main.py
- [[policy.py]] - code - app/policy.py
- [[re]] - concept
- [[sign_policy()]] - code - app/policy.py
- [[signed_policy()]] - code - tests/conftest.py
- [[test_gate_policy_enforce_and_parity()]] - code - tests/test_policy.py
- [[test_policy.py]] - code - tests/test_policy.py
- [[test_policy_hash_shape_and_stability()]] - code - tests/test_policy.py
- [[test_sign_verify_roundtrip()]] - code - tests/test_policy.py
- [[unsigned_policy()]] - code - tests/conftest.py
- [[verify_policy()]] - code - app/policy.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/Policy_Engine__Hash
SORT file.name ASC
```

## Connections to other communities
- 22 edges to [[_COMMUNITY_Telemetry & Severity Models]]
- 8 edges to [[_COMMUNITY_Gateway Safety Gate & GSM Failover]]
- 5 edges to [[_COMMUNITY_API & Wellness LLM Path]]
- 4 edges to [[_COMMUNITY_WORM Audit Log]]
- 2 edges to [[_COMMUNITY_Constitution & Safety Gates]]
- 2 edges to [[_COMMUNITY_Stage 1 Policy & Worker]]
- 1 edge to [[_COMMUNITY_Consent Management]]

## Top bridge nodes
- [[lifespan()]] - degree 11, connects to 5 communities
- [[policy.py]] - degree 19, connects to 4 communities
- [[GatePolicy]] - degree 20, connects to 2 communities
- [[compute_policy_hash()]] - degree 11, connects to 2 communities
- [[generate_policy_keys.py]] - degree 7, connects to 2 communities