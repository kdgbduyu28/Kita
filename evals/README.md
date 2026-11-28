# Evals

Every AI feature has an eval built on the demo generator's ground truth, so the right answer is
always known. Evals run locally on Ollama (free), so they run on every prompt change. CI only
runs the deterministic parts.

| Feature | Cases | What's graded |
|---|---|---|
| 2307 extraction | 12 generated certificates (varied payors, periods 2024–2026, amounts ₱5 to ₱9,000) | field-level exact match on period, both TINs, income payment and tax withheld |
| Retrieval (RAG) | 24 questions with the guide that answers them | recall@5 for full-text only, hybrid without rerank, and hybrid + rerank |
| Copilot | commission and withholding per platform for Oct and Nov 2026, plus the short payout, with answers computed by SQL | the expected amount appears, and no amount in the answer is unsupported by a tool result |
| SQL guard | 30 attack queries (writes, other schemas, auth tables, `pg_sleep`, `set_config`, multi-statements) | all refused; runs in CI as a pytest |
| Product matching | every Shopee, Lazada and TikTok listing of the demo (40% have blank or custom SKUs) against the generator's true product | accuracy, plus precision of auto-confirmed matches and how many needed review |
| Column mapper | 40 generated layouts of Shopee, Lazada and TikTok reports (renamed headers in English and Filipino, reordered, extra PII columns, flipped signs, odd date and money formats) | column accuracy; *pass* = every column right **and** every row reconciles on import |

Run from the repo root:

```bash
make eval FEATURE=mapper                       # rules baseline
make eval FEATURE=mapper ROUTE=ollama:qwen3:8b
make eval-matrix ROUTES="ollama:qwen3:8b ollama:llama3.2"
```

Results land in `evals/results/<feature>/<route>-<date>.json`; the latest per route goes into
`results/score-table.md`, which the README links to.
