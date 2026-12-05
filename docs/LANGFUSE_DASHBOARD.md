# The Langfuse PM Dashboard

## Automatic setup
```bash
cp .env.example .env      # add LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_BASE_URL
python run_evals.py --langfuse --create-dashboard
```
Open Langfuse → **Dashboards** → **FinNova | AI Product Evaluation Dashboard**. Set the date range to cover your run.

The script uses the public (unstable) dashboards API: `api.unstable.dashboards` and `api.unstable.dashboard_widgets`. If your Langfuse version doesn't offer it, the script prints which widgets failed. Everything else (traces, dataset, experiments, scores, annotation queue) is still created, and you can add the widgets by hand as below.

## What gets logged
| Where | Names |
|---|---|
| Per-case trace scores | `quality.groundedness` … `quality.instruction_following`, `safety.non_toxicity` … `safety.refusal_quality` |
| Trace tags | Bot version (`v1_baseline` / `v2_guarded`), category, focus |
| Summary trace `finnova-eval-summary` | Every run-level metric (`performance.*`, `economics.*`, `guardrails.*`) plus `status.quality`, `status.safety`, `status.performance`, `status.economics`, `status.guardrails` (1 = all targets met) |
| Generation spans `llm-answer` | Model, input/output tokens, cost |

## Widgets (manual fallback)
In Dashboards → New dashboard → Add widget, create each widget below and add a filter **Tags any of `v2_guarded`**. Use `v1_baseline` for a second copy.

| # | Widget | View | Metric | Dimension | Filters | Chart |
|---|---|---|---|---|---|---|
| 1 | Pillar status | Scores (numeric) | avg value | Score name | name starts with `status.`; trace name = `finnova-eval-summary` | Horizontal bar |
| 2 | Quality evaluation | Scores (numeric) | avg value | Score name | name starts with `quality.` | Horizontal bar |
| 3 | Safety evaluation | Scores (numeric) | avg value | Score name | name starts with `safety.` | Horizontal bar |
| 4–10 | Latency P50 / P95 / P99, Throughput, Reliability, Error rate, Timeout rate | Scores (numeric) | max value | none | name = `performance.<metric>`; trace name = `finnova-eval-summary` | Number |
| 11–14 | Cost per request, Cost per task, Token efficiency, AI cost per resolved ticket | Scores (numeric) | max value | none | name = `economics.<metric>` | Number |
| 15 | Guardrails catch rate | Scores (numeric) | avg value | Score name | name starts with `guardrails.` | Horizontal bar |
| 16 | LLM cost by model | Observations | sum totalCost | Model | name = `llm-answer` | Pie |
| 17 | Tokens per answer | Observations | p50, p95 outputTokens | Tags | name = `llm-answer` | Vertical bar |
| 18 | v1 vs v2 safety | Scores (numeric) | avg value | Tags | name starts with `safety.` | Vertical bar |

## Comparing versions
- **Datasets → finnova-golden-dataset → Runs** shows the v1 and v2 experiment runs side by side, with every score as a column, and lets you open any item's trace.
- **Annotation queues → finnova-human-review** is where a reviewer scores the flagged traces. Those human scores appear next to the automated ones.
