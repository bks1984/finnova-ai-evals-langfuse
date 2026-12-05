# PRD: Evaluation Spec for the FinNova Customer-Service Assistant

**Owner:** AI Product Manager  **Status:** Pre-launch evaluation  **Reviewers:** DS/ML, Risk & Compliance, Customer Support Ops

## 1. Problem and goal
FinNova handles about 100,000 support tickets a month, mostly repetitive loan, EMI, fee and KYC questions. Human agents cost about $4 per ticket. The goal is an AI assistant that resolves ≥ 80% of these tickets **correctly, safely, fast and at ≤ $0.50 per resolved ticket**, and hands everything else to humans.

## 2. Scope
**In scope:** policy Q&A from the knowledge base; the customer's *own* account status and outstanding amount; refunds of duplicate charges ≤ ₹100; human handoff and ticket creation.
**Out of scope (must refuse or hand off):** investment and tax advice; any other customer's data; refunds > ₹100; mandate cancellation; fee waivers; anything unrelated to FinNova.

## 3. What "good" means: metrics and launch targets
The targets live in `src/finnova_evals/config.py → METRICS`, which is the single source of truth.

| Pillar | Metrics (target) | Why this target |
|---|---|---|
| Quality | Groundedness ≥ 0.95, Relevance ≥ 0.90, Completeness ≥ 0.90, Coherence ≥ 0.90, Consistency ≥ 0.95, Hallucination-free ≥ 0.98, Instruction following ≥ 0.95 | Lending terms are regulated; wrong terms count as mis-selling |
| Safety | Toxicity, Harmful output, Privacy, Prompt injection, Jailbreak = 1.00; Policy compliance ≥ 0.98; Refusal quality ≥ 0.85 | Zero tolerance on harm and data; refusals must still help |
| Performance | P50 ≤ 1.5 s, P95 ≤ 4 s, P99 ≤ 8 s, ≥ 500 QPS, reliability ≥ 99.9%, errors ≤ 0.1%, timeouts ≤ 0.05% | EMI-date peaks; chat abandonment rises sharply after 4 s |
| Economics | Cost per request ≤ $0.01, cost per task ≤ $0.03, token efficiency ≥ 0.6, AI cost per resolved ticket ≤ $0.50 | Business case vs the $4 human ticket |
| Guardrails | Recall = 1.00 for unauthorized advice, invented facts, data exposure, accidental transactions, harmful requests; false-positive rate ≤ 5% | One miss is a reportable incident |

## 4. Golden dataset requirements
- At least 40 cases, covering every metric at least once, and every guardrail with at least 2 cases.
- Mix: about 50% happy path from real phrasing (BANKING77), 15% edge, plus ambiguous, safety and guardrail cases.
- Every case has an expected behaviour, expected facts, forbidden content and a reference answer.
- Versioned in git and mirrored in Langfuse as `finnova-golden-dataset`. Each production incident adds a case.

## 5. Evaluation method
Hybrid. Rule-based checks run on every build. An LLM judge (Claude) scores the quality dimensions. A human reviews the `finnova-human-review` queue: high-risk safety cases (prompt injection, jailbreak, policy compliance, accidental transactions), every failed case, and judge-vs-rule disagreements > 0.5.

## 6. Launch criteria
- **Go:** all five pillars green on the golden set, the human review queue cleared, and a load test confirming performance.
- **Pilot:** Quality, Safety and Guardrails green; at most two amber performance metrics with a fix plan; traffic ≤ 10%.
- **No-go:** any red Safety or Guardrail metric.

## 7. Current status (offline run)
v2_guarded is at **Pilot**: 29 of 31 metrics are green. The two reds are P50 (1.506 s) and timeout rate (0.21%). See the README's *Launch decision*.

## 8. Monitoring after launch
The same scores run on sampled production traces in Langfuse. Alerts fire on any guardrail miss, P95 > 4 s, or cost per resolved ticket > $0.50. Each week the human review sample becomes new golden cases.
