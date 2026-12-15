---
type: community
cohesion: 0.26
members: 15
---

# Consent Management

**Cohesion:** 0.26 - loosely connected
**Members:** 15 nodes

## Members
- [[dot-__init__()_3]] - code - app/consent.py
- [[dot-get()]] - code - app/consent.py
- [[dot-grant()]] - code - app/consent.py
- [[dot-is_live_within_bound()]] - code - app/consent.py
- [[dot-is_revoked_at()]] - code - app/consent.py
- [[dot-revoke()]] - code - app/consent.py
- [[dot-revoked()]] - code - app/models.py
- [[Bangladesh PDPA 2026 consent registry with live =30s revocation.]] - rationale - app/consent.py
- [[ConsentManager]] - code - app/consent.py
- [[ConsentRecord]] - code - app/models.py
- [[Revocation must be observable no later than MAX_REVOCATION_LATENCY_S.]] - rationale - app/consent.py
- [[consent.py]] - code - app/consent.py
- [[datetime]] - code
- [[test_consent_grant_and_revoke()]] - code - tests/test_consent.py
- [[test_consent_live_bound_default()]] - code - tests/test_consent.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/Consent_Management
SORT file.name ASC
```

## Connections to other communities
- 7 edges to [[_COMMUNITY_Telemetry & Severity Models]]
- 6 edges to [[_COMMUNITY_API & Wellness LLM Path]]
- 1 edge to [[_COMMUNITY_Policy Engine & Hash]]
- 1 edge to [[_COMMUNITY_Stage 1 Policy & Worker]]

## Top bridge nodes
- [[ConsentManager]] - degree 15, connects to 4 communities
- [[ConsentRecord]] - degree 12, connects to 2 communities
- [[consent.py]] - degree 6, connects to 2 communities
- [[test_consent_grant_and_revoke()]] - degree 6, connects to 1 community
- [[test_consent_live_bound_default()]] - degree 3, connects to 1 community