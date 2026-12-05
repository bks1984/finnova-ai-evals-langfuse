"""FinNova AI Evals: run the golden dataset through both bot versions, score all
four pillars + guardrails, write results/ and (optionally) push to Langfuse.

Examples
  python run_evals.py                         # offline, both versions, HTML dashboard
  python run_evals.py --langfuse              # + traces, dataset runs, scores in Langfuse
  python run_evals.py --langfuse --create-dashboard
  python run_evals.py --claude --judge        # real Claude answers + Claude LLM-as-a-judge
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from finnova_evals import report  # noqa: E402
from finnova_evals.config import METRICS, VERSIONS, claude_enabled, langfuse_enabled  # noqa: E402
from finnova_evals.pipeline import run_version, save  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versions", nargs="+", default=list(VERSIONS), choices=list(VERSIONS))
    ap.add_argument("--claude", action="store_true", help="generate answers with Claude (needs credentials)")
    ap.add_argument("--judge", action="store_true", help="use Claude as LLM-as-a-judge for quality metrics")
    ap.add_argument("--langfuse", action="store_true", help="log traces, dataset runs and scores to Langfuse")
    ap.add_argument("--create-dashboard", action="store_true", help="create the PM dashboard in Langfuse")
    args = ap.parse_args()

    use_claude = args.claude or claude_enabled()
    judge = None
    if args.judge:
        from finnova_evals.evaluators.judge import ClaudeJudge
        judge = ClaudeJudge()
    if (args.langfuse or args.create_dashboard) and not langfuse_enabled():
        print("Langfuse keys missing: set LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_BASE_URL (see .env.example)")
        return 2

    results = {}
    for v in args.versions:
        print(f"\n=== {v} ({'claude' if use_claude else 'simulated'} backend) ===")
        if args.langfuse:
            from finnova_evals.langfuse_integration import run_experiment
            exp = run_experiment(v, use_claude, judge)
            res = _from_experiment(v, use_claude, judge, exp)
            print(f"Langfuse experiment: {exp.get('experiment_url')}")
        else:
            res = run_version(v, use_claude, judge)
        print("saved", save(res))
        _print(res)
        results[v] = res

    if args.create_dashboard:
        from finnova_evals.langfuse_integration import create_dashboard
        create_dashboard("v2_guarded" if "v2_guarded" in args.versions else args.versions[0])

    out = report.build(results)
    summary = {v: {"pillar_status": r["pillar_status"], "metrics": r["metrics"]} for v, r in results.items()}
    (out.parent / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nDashboard: {out}")
    return 0


def _from_experiment(version, use_claude, judge, exp) -> dict:
    from datetime import datetime, timezone
    return {"version": version, "description": VERSIONS[version].description,
            "backend": "claude" if use_claude else "simulated", "judge": "claude" if judge else "rule-based",
            "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "n_cases": len(exp["records"]),
            "metrics": exp["metrics"], "status": exp["status"], "pillar_status": exp["pillar_status"],
            "details": exp["details"], "langfuse_run": exp["run_name"],
            "human_review_queue": [r["case"]["id"] for r in exp["records"] if r["needs_human_review"]],
            "cases": exp["records"]}


def _print(res: dict) -> None:
    for p, ok in res["pillar_status"].items():
        print(f"  {'PASS' if ok else 'FAIL'}  {p}")
    for m in METRICS:
        if m.key in res["metrics"]:
            v = res["metrics"][m.key]
            flag = "ok " if res["status"].get(m.key) else "RED"
            print(f"     {flag} {m.label:45s} {v!s:>12}  target {m.op} {m.target}")


if __name__ == "__main__":
    raise SystemExit(main())
