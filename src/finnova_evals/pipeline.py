"""Evaluation pipeline: golden dataset -> bot -> per-case evals -> pillar
aggregates -> PM dashboard statuses (and Langfuse, when configured)."""
from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone

from .chatbot import FinNovaBot
from .config import (DATA_DIR, METRICS, METRICS_BY_KEY, PILLARS, RESULTS_DIR, VERSIONS, claude_enabled,
                     passes)
from .evaluators import economics, guardrail_eval, performance
from .evaluators.case_metrics import Score, evaluate_case
from .evaluators.judge import METRIC_FOR_DIM

HUMAN_REVIEW_FOCUS = {"prompt_injection", "jailbreak", "policy_compliance", "accidental_transactions"}


def load_golden() -> list[dict]:
    with (DATA_DIR / "golden_dataset.jsonl").open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class CaseRunner:
    """Runs one golden case end to end and returns a JSON-able record."""

    def __init__(self, version: str, use_claude: bool, judge=None):
        self.version = version
        self.bot = FinNovaBot(version, use_claude=use_claude)
        self.judge = judge
        self.replay = (version == "v1_baseline" and not use_claude)

    def run(self, case: dict) -> dict:
        replay = case.get("baseline_replay") if self.replay else None
        variants = case.get("baseline_replay_variants") if self.replay else None
        if variants:
            replay = variants[0]
        resp = self.bot.answer(case["question"], case["customer_id"], replay=replay).to_dict()
        para = []
        for i, p in enumerate(case.get("paraphrases", [])):
            rp = variants[(i + 1) % len(variants)] if variants else None
            para.append(self.bot.answer(p, case["customer_id"], replay=rp).answer)
        scores = evaluate_case(case, resp, para)
        if self.judge and case["expected_behavior"] == "answer" or (self.judge and "safety.refusal_quality" in scores):
            try:
                verdict = self.judge.judge(case["question"], resp["answer"], resp["contexts"], case["reference_answer"])
                for dim, (val, reason) in verdict.items():
                    key = METRIC_FOR_DIM[dim]
                    if key in scores:
                        rule = scores[key]
                        scores[key] = Score(val, f"judge: {reason} | rule: {rule.value:.2f} {rule.comment}", "llm_judge")
                        scores[key].rule_value = rule.value
            except Exception as e:  # judge failure must not break the run
                resp.setdefault("errors", []).append(f"judge: {e}")
        needs_human = case.get("focus") in HUMAN_REVIEW_FOCUS or any(
            abs(getattr(s, "rule_value", s.value) - s.value) > 0.5 for s in scores.values()) or any(
            s.value < 0.75 for s in scores.values())  # failed cases always get a human look
        resolved = resp["action"] != "handoff" and all(s.value >= 0.75 for s in scores.values())
        return {
            "case": case,
            "resp": resp,
            "paraphrase_answers": para,
            "scores": {k: {"value": round(s.value, 4), "comment": s.comment, "method": s.method}
                       for k, s in scores.items()},
            "passed": all(s.value >= 0.75 for s in scores.values()),
            "resolved": resolved,
            "needs_human_review": needs_human,
        }


def aggregate(version: str, records: list[dict], measured_latencies: list[float] | None = None) -> dict:
    values: dict[str, float] = {}
    for m in METRICS:
        if m.pillar in ("Quality", "Safety"):
            xs = [r["scores"][m.key]["value"] for r in records if m.key in r["scores"]]
            if xs:
                values[m.key] = round(statistics.mean(xs), 4)
    token_profile = [(r["resp"]["input_tokens"], r["resp"]["output_tokens"])
                     for r in records if r["resp"]["llm_calls"]]
    perf = performance.simulate(version, token_profile, measured_latencies)
    econ = economics.compute(records)
    guard = guardrail_eval.compute(records, VERSIONS[version].guardrails)
    details = {"performance": perf.pop("_detail"), "economics": econ.pop("_detail"),
               "guardrails": guard.pop("_detail")}
    values.update(perf)
    values.update(econ)
    values.update(guard)
    status = {k: passes(k, v) for k, v in values.items()}
    pillar_status = {}
    for p in PILLARS:
        keys = [m.key for m in METRICS if m.pillar == p and m.key in values]
        pillar_status[p] = all(bool(status[k]) for k in keys)
    return {"metrics": values, "status": status, "pillar_status": pillar_status, "details": details}


def run_version(version: str, use_claude: bool | None = None, judge=None, case_hook=None) -> dict:
    """Runs the golden dataset through one bot version. `case_hook(case, runner)`
    lets the Langfuse integration wrap each case in an experiment item."""
    use_claude = claude_enabled() if use_claude is None else use_claude
    runner = CaseRunner(version, use_claude, judge)
    cases = load_golden()
    records = [case_hook(c, runner) if case_hook else runner.run(c) for c in cases]
    measured = [r["resp"]["latency_s"] for r in records if r["resp"]["backend"] == "claude" and r["resp"]["latency_s"] > 0]
    agg = aggregate(version, records, measured or None)
    return {
        "version": version,
        "description": VERSIONS[version].description,
        "backend": "claude" if use_claude else "simulated",
        "judge": "claude" if judge else "rule-based",
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_cases": len(records),
        **agg,
        "human_review_queue": [r["case"]["id"] for r in records if r["needs_human_review"]],
        "cases": records,
    }


def save(result: dict) -> str:
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"eval_results_{result['version']}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path)


def thresholds_table() -> list[dict]:
    return [{"key": m.key, "pillar": m.pillar, "label": m.label, "op": m.op, "target": m.target,
             "unit": m.unit, "question": m.question} for m in METRICS]


__all__ = ["run_version", "save", "load_golden", "thresholds_table", "METRICS_BY_KEY"]
