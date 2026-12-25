# Reports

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
