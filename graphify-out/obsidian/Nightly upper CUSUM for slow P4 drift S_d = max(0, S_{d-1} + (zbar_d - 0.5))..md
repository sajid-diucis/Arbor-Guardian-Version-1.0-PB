---
source_file: "services/gateway_stage1/bayesian_model.py"
type: "rationale"
community: "Stage 1 Bayesian Model"
location: "L102"
tags:
  - graphify/rationale
  - graphify/EXTRACTED
  - community/Stage_1_Bayesian_Model
---

# Nightly upper CUSUM for slow P4 drift: S_d = max(0, S_{d-1} + (zbar_d - 0.5)).

## Connections
- [[NightlyCUSUM]] - `rationale_for` [EXTRACTED]

#graphify/rationale #graphify/EXTRACTED #community/Stage_1_Bayesian_Model