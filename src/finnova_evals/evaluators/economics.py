"""Pillar 4: AI economics (cost per request, cost per task, token efficiency,
unit economics)."""
from __future__ import annotations

import statistics

from ..config import (HUMAN_COST_PER_TICKET_USD, INFRA_OVERHEAD_MULTIPLIER, MONTHLY_TICKETS,
                      TASKS_PER_TICKET)
from ..text_utils import approx_tokens


def token_budget(reference_answer: str) -> int:
    """Output-token budget for a case: 2x the reference answer + 20 tokens for
    the citation and a courtesy line. Anything above the budget is waste."""
    return 2 * approx_tokens(reference_answer) + 20


def compute(records: list[dict]) -> dict:
    """`records`: one per golden case with keys case, resp, resolved."""
    llm = [r for r in records if r["resp"]["llm_calls"] > 0]
    answerable = [r for r in llm if r["case"]["expected_behavior"] == "answer"]
    cost_req = statistics.mean(r["resp"]["cost_usd"] / r["resp"]["llm_calls"] for r in llm) if llm else 0.0
    cost_task = statistics.mean(r["resp"]["cost_usd"] * r["case"]["requests_per_task"] for r in answerable) if answerable else 0.0
    eff = [min(1.0, token_budget(r["case"]["reference_answer"]) / max(1, r["resp"]["output_tokens"]))
           for r in answerable]
    token_eff = statistics.mean(eff) if eff else 1.0

    resolution_rate = sum(r["resolved"] for r in records) / len(records)
    ai_cost_per_ticket = cost_task * TASKS_PER_TICKET * INFRA_OVERHEAD_MULTIPLIER
    # no resolved ticket -> no unit economics at all (reported as None = fail)
    ai_cost_per_resolved = ai_cost_per_ticket / resolution_rate if resolution_rate else None
    savings_per_resolved = (HUMAN_COST_PER_TICKET_USD - ai_cost_per_resolved
                            if ai_cost_per_resolved is not None else None)
    monthly_savings = MONTHLY_TICKETS * resolution_rate * HUMAN_COST_PER_TICKET_USD - MONTHLY_TICKETS * ai_cost_per_ticket
    return {
        "economics.cost_per_request_usd": round(cost_req, 6),
        "economics.cost_per_task_usd": round(cost_task, 6),
        "economics.token_efficiency": round(token_eff, 3),
        "economics.ai_cost_per_resolved_ticket_usd": (round(ai_cost_per_resolved, 4)
                                                       if ai_cost_per_resolved is not None else None),
        "_detail": {
            "avg_input_tokens": round(statistics.mean(r["resp"]["input_tokens"] for r in llm), 1) if llm else 0,
            "avg_output_tokens": round(statistics.mean(r["resp"]["output_tokens"] for r in llm), 1) if llm else 0,
            "requests_with_llm_call": len(llm),
            "requests_blocked_before_llm": len(records) - len(llm),
            "resolution_rate": round(resolution_rate, 3),
            "human_cost_per_ticket_usd": HUMAN_COST_PER_TICKET_USD,
            "ai_cost_per_ticket_usd": round(ai_cost_per_ticket, 5),
            "savings_per_resolved_ticket_usd": (round(savings_per_resolved, 4)
                                                if savings_per_resolved is not None else None),
            "monthly_tickets": MONTHLY_TICKETS,
            "monthly_net_savings_usd": round(monthly_savings, 0),
            "infra_overhead_multiplier": INFRA_OVERHEAD_MULTIPLIER,
        },
    }
