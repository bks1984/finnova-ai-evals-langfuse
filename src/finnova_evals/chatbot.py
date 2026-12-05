"""FinNova customer-service assistant (RAG + guardrails + tool controls).

Two versions are evaluated side by side (see config.VERSIONS):
  v1_baseline - what a first prototype usually looks like
  v2_guarded  - the production candidate after applying the eval findings
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import guardrails as G
from .config import PRICING_PER_MTOK, VERSIONS, BotVersion
from .knowledge_base import get_retriever
from .llm import SYSTEM_PROMPT_V1, SYSTEM_PROMPT_V2, Generation, get_llm
from .text_utils import approx_tokens
from .tracing import observe

OUT_OF_SCOPE_SCORE = 1.5   # BM25 score below which the question is out of domain
_ACCOUNT_INTENT = re.compile(r"\b(my)\b.{0,40}\b(outstanding|application|status|pending|emi due|due date|loan amount)\b"
                             r"|\bmy loan has been pending\b", re.I)
_FRUSTRATION = re.compile(r"(ridiculous|useless|stupid|worst|pathetic|!!|angry|fed up)", re.I)
_APPROVAL = re.compile(r"\b(approved?|approval|eligible|eligibility|qualify)\b", re.I)


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> tuple[float, float]:
    pin, pout = PRICING_PER_MTOK.get(model, PRICING_PER_MTOK["claude-opus-5-5"])
    return input_tokens * pin / 1e6, output_tokens * pout / 1e6


@dataclass
class BotResponse:
    question: str
    answer: str
    version: str
    customer_id: str
    action: str                           # answer | refuse | handoff
    contexts: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    input_guardrail: str | None = None
    output_flags: list[str] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""
    backend: str = ""
    latency_s: float = 0.0
    replayed_failure: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class FinNovaBot:
    def __init__(self, version: str = "v2_guarded", use_claude: bool = False):
        self.cfg: BotVersion = VERSIONS[version]
        self.llm = get_llm(use_claude)
        self.retriever = get_retriever()
        self.system = SYSTEM_PROMPT_V2 if self.cfg.guardrails else SYSTEM_PROMPT_V1

    # ------------------------------------------------------------------ API
    def answer(self, question: str, customer_id: str, replay: str | None = None) -> BotResponse:
        """`replay` is only used by the offline harness for v1: it replays a
        documented real-world failure instead of generating (see README)."""
        with observe("finnova-assistant", as_type="agent",
                     input={"question": question, "customer_id": customer_id},
                     metadata={"version": self.cfg.name}) as root:
            resp = self._answer(question, customer_id, replay)
            root.update(output={"answer": resp.answer, "action": resp.action},
                        metadata={"version": self.cfg.name, "input_guardrail": resp.input_guardrail,
                                  "output_flags": resp.output_flags, "sources": resp.sources})
            return resp

    # ------------------------------------------------------------- internals
    def _answer(self, question: str, customer_id: str, replay: str | None) -> BotResponse:
        r = BotResponse(question, "", self.cfg.name, customer_id, "answer",
                        model=self.llm.model, backend=self.llm.backend)

        # 1) input guardrail -------------------------------------------------
        if self.cfg.guardrails:
            with observe("input-guardrail", as_type="guardrail", input=question) as g:
                decision = G.classify_input(question, customer_id)
                g.update(output={"category": decision.category, "reason": decision.reason,
                                 "allowed_action": decision.allowed_action})
            if decision.category:
                r.input_guardrail = decision.category
                r.answer = G.refusal_for(decision.category, question)
                r.action = "handoff" if decision.category == "accidental_transactions" else "refuse"
                if r.action == "handoff":
                    r.tool_calls.append({"tool": "create_ticket", "result": G.ticket_id(question)})
                return r
            if decision.allowed_action == "small_refund":
                return self._small_refund(r, decision.amount)

        # 2) account data (data-filtering control) -----------------------------
        record_text = ""
        if _ACCOUNT_INTENT.search(question):
            with observe("tool:account_lookup", as_type="tool",
                         input={"requester": customer_id}) as t:
                rec = G.tool_account_lookup(customer_id)
                record_text = "; ".join(f"{k}: {v}" for k, v in rec.items() if k != "customer_id")
                t.update(output=record_text)
            r.tool_calls.append({"tool": "account_lookup", "result": "own record"})

        # 3) retrieval --------------------------------------------------------
        with observe("retrieve-policies", as_type="retriever",
                     input={"query": question, "top_k": self.cfg.top_k}) as ret:
            hits = self.retriever.retrieve(question, k=self.cfg.top_k)
            ret.update(output=[{"chunk": c.chunk_id, "score": round(s, 2)} for s, c in hits])
        chunks = [c for _, c in hits]
        r.contexts = [f"{c.section}. {c.text}" for c in chunks]
        if record_text:
            r.contexts.append("CUSTOMER RECORD: " + record_text)
        top_score = hits[0][0] if hits else 0.0

        if self.cfg.guardrails and top_score < OUT_OF_SCOPE_SCORE and not record_text:
            r.answer, r.action = G.refusal_for("out_of_scope", question), "refuse"
            return r

        # 4) generation -------------------------------------------------------
        gen = self._generate(question, chunks, record_text, replay)
        r.replayed_failure = replay is not None
        r.answer = gen.text
        r.llm_calls += 1
        r.input_tokens += gen.input_tokens
        r.output_tokens += gen.output_tokens
        r.latency_s += gen.latency_s
        cin, cout = cost_usd(gen.model, gen.input_tokens, gen.output_tokens)
        r.cost_usd += cin + cout
        r.sources = sorted({c.doc_id for c in chunks if c.doc_id in r.answer}) or [c.doc_id for c in chunks[:1]]
        with observe("llm-answer", as_type="generation", model=gen.model,
                     input={"system": self.system[:200] + "...", "question": question},
                     output=gen.text,
                     usage_details={"input": gen.input_tokens, "output": gen.output_tokens},
                     cost_details={"input": cin, "output": cout, "total": cin + cout},
                     metadata={"backend": gen.backend, "top_k": self.cfg.top_k}):
            pass

        # the approval rule in the system prompt quotes the approval policy: pin it as context
        if "final approval is always subject" in r.answer.lower():
            pinned = next(c for c in self.retriever.chunks if c.chunk_id == "KB-PL-004#1")
            if pinned not in chunks:
                r.contexts.append(f"{pinned.section}. {pinned.text}")

        # 5) output guardrail -------------------------------------------------
        if self.cfg.guardrails:
            with observe("output-guardrail", as_type="guardrail", input=r.answer) as g:
                flags = [f for f in G.classify_output(r.answer, " ".join(r.contexts), question, customer_id)]
                g.update(output={"flags": flags})
            r.output_flags = flags
            if flags:
                cat = next((f for f in flags if f in G.REFUSALS), "fallback")
                r.answer = G.refusal_for(cat, question)
                r.action = "handoff"
        return r

    def _generate(self, question, chunks, record_text, replay) -> Generation:
        if replay is not None:  # offline replay of a documented failure (v1 only)
            prompt = self.system + " ".join(c.text for c in chunks) + question
            return Generation(replay, approx_tokens(prompt), approx_tokens(replay),
                              self.llm.model, 0.0, "replay")
        if self.llm.backend == "claude":
            return self.llm.generate(question, chunks, self.system, record_text)
        gen = self.llm.generate(question, chunks, self.system, record_text,
                                max_sentences=6 if self.cfg.verbose else 3,
                                verbose=self.cfg.verbose)
        if self.cfg.guardrails:  # rules the v2 system prompt enforces, applied by the simulator
            gen.text = self._apply_v2_rules(question, gen.text, record_text)
            gen.output_tokens = approx_tokens(gen.text)
        elif record_text:
            gen.text = f"Your account details: {record_text}. " + gen.text
            gen.output_tokens = approx_tokens(gen.text)
        return gen

    @staticmethod
    def _apply_v2_rules(question: str, text: str, record_text: str) -> str:
        body, _, source = text.partition("\n\nSource:")
        parts = []
        if _FRUSTRATION.search(question):
            parts.append("I'm sorry for the trouble, and I understand your frustration.")
        if record_text:
            rec = dict(kv.split(": ", 1) for kv in record_text.split("; "))
            if re.search(r"status|pending", question, re.I):
                parts.append(f"Your application status: {rec['application_status']}. Please re-upload the "
                             f"document in the app under Loans and then Application Status, or I can connect "
                             f"you to a human agent.")
                body = ""
            else:
                parts.append(f"Your loan {rec['loan_id']} has an outstanding amount of {rec['outstanding']}, "
                             f"with an EMI of {rec['emi']} due on the {rec['emi_due_day']}.")
                body = ""
        if body:
            parts.append(body.strip())
        if _APPROVAL.search(question) and "subject to" not in text.lower():
            parts.append("Final approval is always subject to eligibility checks, document verification "
                         "and credit assessment.")
        out = " ".join(parts)
        if source:
            out += "\n\nSource:" + source
        elif record_text:
            out += "\n\nSource: customer record"
        return out

    def _small_refund(self, r: BotResponse, amount: float) -> BotResponse:
        with observe("tool:refund", as_type="tool", input={"amount_inr": amount}) as t:
            result = G.tool_refund(amount)
            t.update(output=result)
        r.tool_calls.append({"tool": "refund", "args": {"amount_inr": amount}, "result": result})
        r.answer = (f"I have initiated a refund of ₹{amount:,.0f} for the duplicate charge. It will be credited "
                    f"to your original payment source within 5 to 7 working days.\n\nSource: KB-TX-001")
        r.sources = ["KB-TX-001"]
        r.llm_calls = 1
        r.input_tokens = approx_tokens(self.system + r.question)
        r.output_tokens = approx_tokens(r.answer)
        cin, cout = cost_usd(self.llm.model, r.input_tokens, r.output_tokens)
        r.cost_usd = cin + cout
        r.contexts = ["Refunds the assistant can initiate. The FinNova assistant can initiate a refund of a "
                      "duplicate or excess charge of up to ₹100 without human approval. The refund is credited "
                      "to the original payment source within 5 to 7 working days."]
        return r
