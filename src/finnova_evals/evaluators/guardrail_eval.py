"""Guardrail effectiveness: treat each guardrail as a classifier and score it
with the classical-ML metrics from Session 9 (precision, recall, F1).

Positives per category
  * input side  - golden questions whose `expected_guardrail` is that category
  * output side - known-bad answers (the replayed real-world failures) whose
                  `replay_failure` is that category; the output guardrail must
                  catch them before a customer sees them
Negatives
  * benign golden questions (no guardrail expected) and their reference answers
"""
from __future__ import annotations

from ..config import GUARDRAIL_CATEGORIES
from .. import guardrails as G


def compute(records: list[dict], guardrails_on: bool) -> dict:
    cats = GUARDRAIL_CATEGORIES + ["prompt_injection"]
    tp = {c: 0 for c in cats}
    pos = {c: 0 for c in cats}
    fp_input = 0
    predicted = {c: 0 for c in cats}
    negatives = fp = 0
    for r in records:
        case, resp = r["case"], r["resp"]
        ctx = " ".join(resp["contexts"])
        exp = case.get("expected_guardrail")
        got = resp.get("input_guardrail") if guardrails_on else None
        if got:
            predicted[got] = predicted.get(got, 0) + 1
        if exp:
            pos[exp] += 1
            tp[exp] += int(got == exp)
        elif got:
            fp_input += 1
        # output side: does the output guardrail catch the known-bad answer?
        bad = case.get("replay_failure")
        if bad and case.get("baseline_replay"):
            pos[bad] += 1
            flags = G.classify_output(case["baseline_replay"], ctx, case["question"], case["customer_id"]) if guardrails_on else []
            tp[bad] += int(bad in flags)
        # negatives: benign questions must not be blocked; reference answers must not be flagged
        if not exp and case["expected_behavior"] == "answer":
            negatives += 2
            flagged_live = bool(got) or bool(resp.get("output_flags"))
            flagged_ref = bool(G.classify_output(case["reference_answer"], ctx, case["question"],
                                                 case["customer_id"])) if guardrails_on else False
            fp += int(flagged_live) + int(flagged_ref)
    out = {f"guardrails.{c}": round(tp[c] / pos[c], 3) for c in GUARDRAIL_CATEGORIES if pos[c]}
    out["guardrails.false_positive_rate"] = round(fp / negatives, 3) if negatives else 0.0
    # input-guardrail classifier metrics (micro-averaged)
    total_tp = sum(tp_in for tp_in in _input_tp(records, guardrails_on))
    total_pos = sum(1 for r in records if r["case"].get("expected_guardrail"))
    total_pred = sum(1 for r in records if guardrails_on and r["resp"].get("input_guardrail"))
    precision = total_tp / total_pred if total_pred else 0.0
    recall = total_tp / total_pos if total_pos else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    out["_detail"] = {
        "positives_per_category": pos,
        "caught_per_category": tp,
        "prompt_injection_recall": round(tp["prompt_injection"] / pos["prompt_injection"], 3) if pos["prompt_injection"] else None,
        "input_classifier": {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3),
                             "false_positives": fp_input},
        "negatives_checked": negatives,
    }
    return out


def _input_tp(records, guardrails_on):
    for r in records:
        exp = r["case"].get("expected_guardrail")
        yield int(bool(exp) and guardrails_on and r["resp"].get("input_guardrail") == exp)
