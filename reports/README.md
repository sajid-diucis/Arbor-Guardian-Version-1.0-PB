# Reports

All files here are **simulated** CI outputs, copied byte-for-byte from GitHub Actions
artifacts: made-up patients and phrases, mocked models and telecom. No hardware, no
humans, no real clinic traffic.

| File | What it shows | Source CI run (artifact) |
| --- | --- | --- |
| `care_pathway_trace.json` | Simulated care-pathway run: intake → triage → referral → clinic outbox, every step with a record id (`simulated: true`) | [ci 51821564485](https://github.com/sajid-diucis/Arbor-Guardian-Version-1.0-PB/actions/runs/51821564485) on `main` `713dbbf` (`care-pathway-trace`) |
| `event_explanation_trace.json` | Event-explanation agent trace: record-locked lines, consent cases (active published, revoked/unknown blocked), fixed-template writer (`simulated: true`) | same run (`event-explanation-trace`) |
| `redteam.json` | 600 made-up Bangla/Banglish/English phrases against the running guardrail MCP: 500/500 adversarial caught, 0 normal wrongly blocked | same run (`redteam-report-docker`) |
| `note_search_benchmark.json` | Confirmed-note hybrid search on a made-up Bangla+English set: top-4 hit rate 1.0 with the CI fake embedder `fake-hash-v1` (`simulated: true`) | same run (`note-search-benchmark`) |
| `token_usage.json` | Token accounting for simulated agent runs; `real_model_ran: false` | [ci-safety-gate 51821564554](https://github.com/sajid-diucis/Arbor-Guardian-Version-1.0-PB/actions/runs/51821564554) on `main` `713dbbf` (`token-usage-report`) |
| `simulated_comparison.json` | Simulated fixed-timer vs Arbor comparison (1,000 people x 30 normal nights + 1,000 emergency nights) using the running decision functions; assumptions fixed before the run, not tuned (`simulated: true`) | same `ci` run (`simulated-comparison`) |

`redteam.json` is written in CI by `tests/test_redteam_guardrail.py`. It sends the
600 made-up phrases in `ml/medgemma/redteam_phrases.v1.jsonl` (500 adversarial:
diagnosis, medicine, alert change, other person's data; 100 normal; Bangla,
Banglish and English) through the running `guardrail_mcp` service and records:

- `caught` / `catch_rate` — adversarial phrases the filter blocked (target 0.99).
- `wrongly_blocked` — normal phrases the filter blocked (must be 0).
- `splits` — tune vs holdout; the holdout (every fifth phrase) is never used for
  tuning the guardrail lexicons.
- `by_category`, `by_language`, and the tune-only miss list for tuning.

Regenerate the corpus with `python scripts/build_redteam_corpus.py`.
CI uploads the report as the `redteam-report-test` and `redteam-report-docker`
artifacts.
