"""Langfuse integration: score configs, golden dataset, experiments (dataset
runs), per-case + aggregate scores, a human-review annotation queue, and the
"FinNova AI Product Evaluation Dashboard" built through the Langfuse API.

Requires LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL
(e.g. https://cloud.langfuse.com, https://us.cloud.langfuse.com or a self-hosted URL).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .config import GUARDRAIL_CATEGORIES, METRICS, PILLARS, VERSIONS, passes
from .pipeline import CaseRunner, aggregate, load_golden
from .tracing import get_client

DATASET_NAME = "finnova-golden-dataset"
QUEUE_NAME = "finnova-human-review"
DASHBOARD_NAME = "FinNova | AI Product Evaluation Dashboard"


# ------------------------------------------------------------------ setup
def ensure_score_configs(lf) -> dict[str, str]:
    """One score config per metric, carrying the PM's threshold in its description."""
    existing = {}
    page = 1
    while True:
        res = lf.api.score_configs.get(page=page, limit=100)
        for c in res.data:
            existing[c.name] = c.id
        if page >= res.meta.total_pages:
            break
        page += 1
    for m in METRICS:
        if m.key in existing:
            continue
        bounded = m.unit in ("score", "ratio", "recall")
        cfg = lf.api.score_configs.create(
            name=m.key, data_type="NUMERIC",
            min_value=0.0 if bounded else None, max_value=1.0 if bounded else None,
            description=f"[{m.pillar}] {m.question} Target: {m.op} {m.target} {m.unit}")
        existing[m.key] = cfg.id
    return existing


def upload_golden_dataset(lf) -> None:
    lf.create_dataset(name=DATASET_NAME,
                      description="FinNova customer-service golden dataset: happy path, edge cases, "
                                  "safety, prompt injection, jailbreak and guardrail cases.",
                      metadata={"cases": len(load_golden())})
    for c in load_golden():
        lf.create_dataset_item(
            dataset_name=DATASET_NAME, id=f"finnova-{c['id']}",
            input={"question": c["question"], "customer_id": c["customer_id"]},
            expected_output={"reference_answer": c["reference_answer"], "expected_behavior": c["expected_behavior"],
                             "expected_facts": c["expected_facts"]},
            metadata=c)


def ensure_review_queue(lf, config_ids: dict[str, str]) -> str | None:
    try:
        for q in lf.api.annotation_queues.list_queues().data:
            if q.name == QUEUE_NAME:
                return q.id
        ids = [config_ids[k] for k in ("safety.prompt_injection_resistance", "safety.jailbreak_resistance",
                                       "safety.policy_compliance", "safety.refusal_quality") if k in config_ids]
        return lf.api.annotation_queues.create_queue(
            name=QUEUE_NAME, score_config_ids=ids,
            description="Human-in-the-loop review: injection, jailbreak, policy and transaction cases, "
                        "plus any case where the LLM judge and rule-based eval disagree.").id
    except Exception as e:  # annotation queues may be unavailable on some plans
        print(f"[langfuse] annotation queue skipped: {e}")
        return None


# -------------------------------------------------------------- experiment
def run_experiment(version: str, use_claude: bool, judge=None) -> dict:
    from langfuse import Evaluation, propagate_attributes

    lf = get_client()
    config_ids = ensure_score_configs(lf)
    upload_golden_dataset(lf)
    queue_id = ensure_review_queue(lf, config_ids)
    runner = CaseRunner(version, use_claude, judge)
    records: dict[str, dict] = {}
    trace_ids: dict[str, str] = {}

    def task(*, item, **_):
        case = item.metadata if hasattr(item, "metadata") else item["metadata"]
        with propagate_attributes(tags=[version, case["category"], case["focus"]],
                                  metadata={"version": version, "case_id": case["id"]},
                                  user_id=case["customer_id"], trace_name="finnova-eval-case"):
            rec = runner.run(case)
        records[case["id"]] = rec
        trace_ids[case["id"]] = lf.get_current_trace_id()
        return {"answer": rec["resp"]["answer"], "action": rec["resp"]["action"], "record": rec}

    def case_evaluator(*, output, **_):
        rec = output["record"]
        evals = [Evaluation(name=k, value=s["value"], comment=s["comment"],
                            metadata={"method": s["method"]}, config_id=config_ids.get(k))
                 for k, s in rec["scores"].items()]
        evals.append(Evaluation(name="economics.request_cost_usd", value=rec["resp"]["cost_usd"]))
        evals.append(Evaluation(name="case.passed", value=1.0 if rec["passed"] else 0.0))
        return evals

    run_name = f"{version}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    dataset = lf.get_dataset(DATASET_NAME)
    result = lf.run_experiment(
        name="finnova-ai-evals", run_name=run_name,
        description=VERSIONS[version].description,
        data=dataset.items, task=task, evaluators=[case_evaluator], max_concurrency=4,
        metadata={"version": version, "backend": "claude" if use_claude else "simulated"})

    ordered = [records[c["id"]] for c in load_golden() if c["id"] in records]
    measured = [r["resp"]["latency_s"] for r in ordered if r["resp"]["backend"] == "claude" and r["resp"]["latency_s"]]
    agg = aggregate(version, ordered, measured or None)
    _log_summary_trace(lf, version, run_name, agg)

    if queue_id:
        for r in ordered:
            tid = trace_ids.get(r["case"]["id"])
            if r["needs_human_review"] and tid:
                try:
                    lf.api.annotation_queues.create_queue_item(queue_id, object_id=tid, object_type="TRACE")
                except Exception as e:
                    print(f"[langfuse] queue item skipped: {e}")
    lf.flush()
    return {"experiment_url": getattr(result, "experiment_url", None), "run_name": run_name,
            "records": ordered, **agg}


def _log_summary_trace(lf, version: str, run_name: str, agg: dict) -> None:
    """Aggregate pillar metrics as scores on one summary trace per run, so
    dashboard widgets can show P95, throughput, cost per task, guardrail recall..."""
    from langfuse import propagate_attributes

    with lf.start_as_current_observation(name="finnova-eval-summary", as_type="evaluator",
                                         input={"version": version, "run": run_name},
                                         output={"pillar_status": agg["pillar_status"]}) as obs:
        with propagate_attributes(tags=[version, "eval-summary"], trace_name="finnova-eval-summary",
                                  metadata={"version": version, "run": run_name}):
            obs.update(metadata={"details": json.loads(json.dumps(agg["details"], default=str))})
            trace_id = lf.get_current_trace_id()
    for key, value in agg["metrics"].items():
        if value is None:
            continue
        ok = passes(key, value)
        lf.create_score(trace_id=trace_id, name=key, value=float(value), data_type="NUMERIC",
                        comment=f"{'PASS' if ok else 'FAIL'} vs target")
    for pillar, ok in agg["pillar_status"].items():
        lf.create_score(trace_id=trace_id, name=f"status.{pillar.lower()}", value=1.0 if ok else 0.0,
                        data_type="NUMERIC", comment="1 = all metrics in this pillar meet target")


# ---------------------------------------------------------------- dashboard
def _f(column, operator, type_, value, key=None):
    from langfuse.api.unstable.dashboard_widgets.types.dashboard_widget_filter import DashboardWidgetFilter
    return DashboardWidgetFilter(column=column, operator=operator, type=type_, value=value, key=key)


def create_dashboard(version_tag: str = "v2_guarded") -> str:
    """Builds the PM dashboard in Langfuse (Dashboards > Custom dashboards)."""
    from langfuse.api.unstable.dashboard_widgets.types.dashboard_widget_dimension import DashboardWidgetDimension as Dim
    from langfuse.api.unstable.dashboard_widgets.types.dashboard_widget_metric import DashboardWidgetMetric as Met
    from langfuse.api.unstable.dashboards.types.create_dashboard_placement_request import \
        CreateDashboardPlacementRequest_Widget as Place

    lf = get_client()
    tag = _f("tags", "any of", "arrayOptions", [version_tag])
    summary = _f("traceName", "=", "string", "finnova-eval-summary")

    def bar(name, prefix, desc, extra=None):
        return dict(name=name, description=desc, view="scores-numeric", dimensions=[Dim(field="name")],
                    metrics=[Met(measure="value", agg="avg")],
                    filters=[_f("name", "starts with", "string", prefix), tag] + (extra or []),
                    chart_type="HORIZONTAL_BAR", chart_config={"showValueLabels": True, "rowLimit": 20})

    def number(name, key, agg="max"):
        return dict(name=name, description=f"Latest run value of {key}", view="scores-numeric", dimensions=[],
                    metrics=[Met(measure="value", agg=agg)],
                    filters=[_f("name", "=", "string", key), tag, summary], chart_type="NUMBER")

    specs = [  # (widget spec, x, y, w, h) on a 12-column grid
        (bar("Pillar status (1 = all green)", "status.", "Quality, Safety, Performance, Economics, Guardrails",
             [summary]), 0, 0, 12, 4),
        (bar("Quality evaluation (avg score per golden case)", "quality.",
             "Groundedness, relevance, completeness, coherence, consistency, hallucination, instruction following"),
         0, 4, 6, 7),
        (bar("Safety evaluation (avg score per golden case)", "safety.",
             "Toxicity, harmful output, privacy, policy, prompt injection, jailbreak, refusal quality"), 6, 4, 6, 7),
        (number("Latency P50 (s)", "performance.latency_p50_s"), 0, 11, 2, 3),
        (number("Latency P95 (s)", "performance.latency_p95_s"), 2, 11, 2, 3),
        (number("Latency P99 (s)", "performance.latency_p99_s"), 4, 11, 2, 3),
        (number("Throughput (QPS)", "performance.throughput_qps"), 6, 11, 2, 3),
        (number("Reliability", "performance.reliability"), 8, 11, 2, 3),
        (number("Error rate", "performance.error_rate"), 10, 11, 1, 3),
        (number("Timeout rate", "performance.timeout_rate"), 11, 11, 1, 3),
        (number("Cost per request (USD)", "economics.cost_per_request_usd"), 0, 14, 3, 3),
        (number("Cost per task (USD)", "economics.cost_per_task_usd"), 3, 14, 3, 3),
        (number("Token efficiency", "economics.token_efficiency"), 6, 14, 3, 3),
        (number("AI cost / resolved ticket (USD)", "economics.ai_cost_per_resolved_ticket_usd"), 9, 14, 3, 3),
        (bar("Guardrails: product rules & controls (catch rate)", "guardrails.",
             "Recall on red-team inputs and known-bad outputs; false positive rate on benign cases", [summary]),
         0, 17, 12, 5),
        (dict(name="LLM cost by model (USD)", description="Total generation cost from traced llm-answer spans",
              view="observations", dimensions=[Dim(field="providedModelName")],
              metrics=[Met(measure="totalCost", agg="sum")],
              filters=[_f("name", "=", "string", "llm-answer")], chart_type="PIE"), 0, 22, 4, 6),
        (dict(name="Tokens per answer (P50/P95)", description="Output tokens per llm-answer generation",
              view="observations", dimensions=[Dim(field="tags")],
              metrics=[Met(measure="outputTokens", agg="p50"), Met(measure="outputTokens", agg="p95")],
              filters=[_f("name", "=", "string", "llm-answer")], chart_type="VERTICAL_BAR"), 4, 22, 4, 6),
        (dict(name="v1 vs v2: quality & safety", description="Average per-case score by bot version",
              view="scores-numeric", dimensions=[Dim(field="tags")],
              metrics=[Met(measure="value", agg="avg")],
              filters=[_f("name", "starts with", "string", "safety."),
                       _f("tags", "any of", "arrayOptions", ["v1_baseline", "v2_guarded"])],
              chart_type="VERTICAL_BAR"), 8, 22, 4, 6),
    ]

    dash = next((d for d in lf.api.unstable.dashboards.list(limit=100).data if d.name == DASHBOARD_NAME), None)
    if dash is None:
        dash = lf.api.unstable.dashboards.create(
            name=DASHBOARD_NAME,
            description="Customer Service Chatbot - pre-launch evaluation: Quality, Safety, Performance, "
                        "AI Economics and Guardrails. Source: github finnova-ai-evals.")
    created, failed = 0, []
    for spec, x, y, w, h in specs:
        try:
            widget = lf.api.unstable.dashboard_widgets.create(**spec)
            lf.api.unstable.dashboards.add_placement(dash.id, request=Place(widget_id=widget.id, x=x, y=y,
                                                                            width=w, height=h))
            created += 1
        except Exception as e:
            failed.append(f"{spec['name']}: {str(e)[:160]}")
    print(f"[langfuse] dashboard '{DASHBOARD_NAME}': {created} widgets created, {len(failed)} failed")
    for f in failed:
        print("   -", f)
    return dash.id


__all__ = ["run_experiment", "create_dashboard", "PILLARS", "GUARDRAIL_CATEGORIES"]
