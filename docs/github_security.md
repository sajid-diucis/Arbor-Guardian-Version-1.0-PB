# GitHub Repository Security & Release

Repo: `sajid-diucis/Arbor-Guardian-Version-1.0-PB` (public), default branch `main`.

## Current live state (verified with `gh`)

- Dependabot vulnerability alerts: **enabled** (`PUT /repos/{owner}/{repo}/vulnerability-alerts`).
- Dependabot automated security fixes: **enabled** (`PUT /repos/{owner}/{repo}/automated-security-fixes`).
- Secret scanning: GitHub enables secret scanning on public repositories automatically; the alerts
  API returns an empty list (no findings at audit time). Push protection for secrets is not
  configurable for free personal public repos but is recommended when the repo moves to an org plan.
- Branch protection: **not enabled yet** — exact commands below. Leave manual until CI is green so
  the required status-check names match the live check runs.

## Enable branch protection on `main`

Run after the CI workflows (`ci`, `ci-safety-gate`) are green on `main`:

```sh
OWNER=sajid-diucis
REPO=Arbor-Guardian-Version-1.0-PB

gh api -X PUT "repos/$OWNER/$REPO/branches/main/protection" \
  -H "Accept: application/vnd.github+json" \
  -F "required_status_checks[strict]=false" \
  -f 'required_status_checks[contexts][]=test (3.12)' \
  -f 'required_status_checks[contexts][]=ingestion' \
  -f 'required_status_checks[contexts][]=stage1' \
  -f 'required_status_checks[contexts][]=gateway-gate' \
  -f 'required_status_checks[contexts][]=cloud-fast-track' \
  -f 'required_status_checks[contexts][]=edge-firmware' \
  -f 'required_status_checks[contexts][]=ai-governance' \
  -f 'required_status_checks[contexts][]=static-analysis' \
  -F "enforce_admins=false" \
  -F "required_pull_request_reviews[required_approving_review_count]=1" \
  -F "required_pull_request_reviews[dismiss_stale_reviews]=true" \
  -F "restrictions=null"
```

Notes:

- The `contexts` values are the live check-run names (`test (3.12)` comes from the matrix in
  `.github/workflows/ci.yml`; the others are job ids in `.github/workflows/ci-safety-gate.yml`).
  Re-verify names with:
  `gh api "repos/$OWNER/$REPO/commits/main/check-runs" --jq '.check_runs[].name'`.
- `enforce_admins=false` keeps admin overrides available during hotfixes; set `true` for stricter
  compliance once the team is comfortable.
- To also require signed commits:
  `gh api -X PATCH "repos/$OWNER/$REPO" -f "security_and_analysis[advanced_security]=..."` is not
  available on free personal repos; instead require signature verification through the branch
  protection UI (Settings → Branches → Require signed commits), or add Org-level policies.

## Secret hygiene

- All private material lives under `local_secrets/` and `.env`, both gitignored (`.gitignore`).
- The committed `device_registry.json` contains **public** P-256 keys only — no private keys.
- Audit before release:
  ```sh
  git ls-files | rg -i '\.(pem|key|p12|pfx)$|\.env|secret|credential'
  git log --all --oneline -- '*.pem' '.env' '*secret*' '*credential*'
  ```

## Release process

1. Merge all work to `main` and confirm both workflows are green.
2. Tag and push:
   ```sh
   git tag -a v3.4.0 -m "Arbor2.0 v3.4 remediation"
   git push origin v3.4.0
   ```
3. Create the GitHub release:
   ```sh
   gh release create v3.4.0 --generate-notes --target main
   ```
