---
type: community
cohesion: 0.23
members: 17
---

# WORM Audit Log

**Cohesion:** 0.23 - loosely connected
**Members:** 17 nodes

## Members
- [[dot-__init__()_1]] - code - app/audit.py
- [[dot-_last_hash()]] - code - app/audit.py
- [[dot-append()]] - code - app/audit.py
- [[dot-verify_chain()]] - code - app/audit.py
- [[Any]] - code
- [[Append-only hash-chained audit log (WORM entry for failover sync).]] - rationale - app/audit.py
- [[Path]] - code
- [[Path_2]] - code
- [[WormAuditLog]] - code - app/audit.py
- [[_hash()]] - code - app/audit.py
- [[_now_iso()]] - code - app/audit.py
- [[audit.py]] - code - app/audit.py
- [[hashlib]] - concept
- [[pathlib]] - concept
- [[test_audit.py]] - code - tests/test_audit.py
- [[test_worm_chain_detects_tamper()]] - code - tests/test_audit.py
- [[test_worm_chain_verifies()]] - code - tests/test_audit.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/WORM_Audit_Log
SORT file.name ASC
```

## Connections to other communities
- 9 edges to [[_COMMUNITY_Telemetry & Severity Models]]
- 7 edges to [[_COMMUNITY_Gateway Safety Gate & GSM Failover]]
- 4 edges to [[_COMMUNITY_Policy Engine & Hash]]
- 2 edges to [[_COMMUNITY_API & Wellness LLM Path]]
- 1 edge to [[_COMMUNITY_Stage 1 Policy & Worker]]

## Top bridge nodes
- [[WormAuditLog]] - degree 16, connects to 3 communities
- [[audit.py]] - degree 12, connects to 3 communities
- [[pathlib]] - degree 6, connects to 3 communities
- [[hashlib]] - degree 6, connects to 2 communities
- [[dot-append()]] - degree 8, connects to 1 community