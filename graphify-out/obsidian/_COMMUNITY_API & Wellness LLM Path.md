---
type: community
cohesion: 0.09
members: 36
---

# API & Wellness LLM Path

**Cohesion:** 0.09 - loosely connected
**Members:** 36 nodes

## Members
- [[dot-is_dev()]] - code - app/config.py
- [[Arbor Guardian v3.6 - non-diagnostic wellness & PERS backend.]] - rationale - app/__init__.py
- [[BaseModel]] - code
- [[BaseSettings]] - code
- [[CriticalPathViolation]] - code - app/llm.py
- [[FastAPI]] - code
- [[GrantRequest]] - code - app/main.py
- [[JSONResponse]] - code
- [[RevokeRequest]] - code - app/main.py
- [[RuntimeError]] - code
- [[Settings]] - code - app/config.py
- [[SummaryRequest]] - code - app/main.py
- [[__init__.py]] - code - app/__init__.py
- [[asyncio_1]] - code
- [[cloud_sync()]] - code - app/main.py
- [[config.py]] - code - app/config.py
- [[contextlib]] - concept
- [[evaluate_event()]] - code - app/main.py
- [[fastapi_responses]] - concept
- [[functools]] - concept
- [[get]] - code
- [[get_consent()]] - code - app/main.py
- [[get_settings()]] - code - app/config.py
- [[grant_consent()]] - code - app/main.py
- [[health()]] - code - app/main.py
- [[llm.py]] - code - app/llm.py
- [[main.py]] - code - app/main.py
- [[post]] - code
- [[pydantic]] - concept
- [[pydantic_settings]] - concept
- [[revoke_consent()]] - code - app/main.py
- [[summarize()]] - code - app/main.py
- [[summarize_wellness()]] - code - app/llm.py
- [[test_llm.py]] - code - tests/test_llm.py
- [[test_llm_labels_noncritical_summary()]] - code - tests/test_llm.py
- [[test_llm_refuses_critical_path()]] - code - tests/test_llm.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/API__Wellness_LLM_Path
SORT file.name ASC
```

## Connections to other communities
- 27 edges to [[_COMMUNITY_Telemetry & Severity Models]]
- 6 edges to [[_COMMUNITY_Consent Management]]
- 5 edges to [[_COMMUNITY_Policy Engine & Hash]]
- 3 edges to [[_COMMUNITY_Gateway Safety Gate & GSM Failover]]
- 2 edges to [[_COMMUNITY_WORM Audit Log]]
- 2 edges to [[_COMMUNITY_Stage 1 Policy & Worker]]

## Top bridge nodes
- [[main.py]] - degree 39, connects to 5 communities
- [[test_llm.py]] - degree 10, connects to 2 communities
- [[summarize_wellness()]] - degree 9, connects to 2 communities
- [[llm.py]] - degree 7, connects to 2 communities
- [[test_llm_refuses_critical_path()]] - degree 7, connects to 2 communities