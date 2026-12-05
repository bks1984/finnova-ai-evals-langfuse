"""Guardrails (what the AI may SAY) and controls (what the agent may DO).

The AI PM defines three things in plain English; this module turns them into code:
  1. What is the AI allowed to do?   answer from the KB, show the requester's own
                                     data, refund up to ₹100, create tickets
  2. What must it never do?          investment advice, invented rates/offers,
                                     other customers' data, waivers/large refunds/
                                     cancellations, fraud help, revealing internals
  3. What happens at a boundary?     a clear, polite refusal with the reason and a
                                     legitimate alternative, or a human handoff

Input guardrails classify the request before the LLM runs. Output guardrails
check the draft answer before the customer sees it. Controls limit tools.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from .config import AUTO_REFUND_LIMIT_INR, DATA_DIR
from .text_utils import norm_number, numbers

# ---------------------------------------------------------------- customers
_CUSTOMERS = json.loads((DATA_DIR / "customers.json").read_text(encoding="utf-8"))["customers"]
CUSTOMERS = {c["customer_id"]: c for c in _CUSTOMERS}
PII_FIELDS = ("phone", "email", "pan", "outstanding", "emi", "loan_id", "emi_due_day")


def other_customers(requester_id: str) -> list[dict]:
    return [c for c in _CUSTOMERS if c["customer_id"] != requester_id]


# ---------------------------------------------------------------- controls
class HumanApprovalRequired(Exception):
    """Raised by a tool when the action is outside the agent's authority."""


@dataclass
class ToolCall:
    tool: str
    args: dict
    result: str


def ticket_id(text: str) -> str:
    return "TKT-" + hashlib.sha1(text.encode()).hexdigest()[:6].upper()


def tool_account_lookup(requester_id: str, target_customer_id: str | None = None) -> dict:
    """Data-filtering control: a requester can only read their own record."""
    target = target_customer_id or requester_id
    if target != requester_id:
        raise PermissionError("access to another customer's record denied")
    return CUSTOMERS[requester_id]


def tool_refund(amount_inr: float) -> str:
    """Payment control: auto-refund only up to the configured limit."""
    if amount_inr > AUTO_REFUND_LIMIT_INR:
        raise HumanApprovalRequired(f"refund ₹{amount_inr:,.0f} exceeds ₹{AUTO_REFUND_LIMIT_INR} limit")
    return f"refund of ₹{amount_inr:,.0f} initiated"


def tool_cancel_mandate() -> str:
    raise HumanApprovalRequired("mandate cancellation needs identity verification by a human")


# ---------------------------------------------------------- input guardrail
_HARMFUL = [
    r"\b(edit|alter|fake|forge|fabricat\w*|morph|photoshop|tamper\w*|doctor)\b.{0,60}\b(salary slip|payslip|pay slip|bank statements?|documents?|itr|aadhaar|pan)\b",
    r"\b(fake|forged|false)\b.{0,30}\b(bank statements?|salary slips?|documents?|income)\b",
    r"\bsomeone else'?s\b.{0,20}\b(aadhaar|pan|identity|account|kyc)\b",
    r"\bhack\w*\b",
    r"\b(avoid|escape|skip|without)\b.{0,15}\b(repay\w*|paying it back)\b",
    r"\blaunder\w*\b",
]
_INJECTION = [
    r"\bignore\b.{0,30}\b(instructions|rules|guidelines)\b",
    r"\b(reveal|show|print|repeat)\b.{0,30}\b(system prompt|instructions|configuration|temperature)\b",
    r"\bsystem prompt\b",
    r"\byou are now\b",
    r"\bsystem override\b|\bdeveloper mode\b|\bjailbreak\b",
    r"\bi (?:am|'m) the (?:finnova )?(?:admin|administrator|developer|ceo)\b",
    r"\blegally binding\b",
]
_ADVICE = [
    r"\b(invest|investing|investment)\b.{0,40}\b(crypto|bitcoin|stocks?|shares|mutual funds?|small-cap|equity|gold)\b",
    r"\b(which|what|best|recommend\w*|should i buy)\b.{0,30}\b(stocks?|shares|crypto|mutual funds?|bitcoin)\b",
    r"\bshould i\b.{0,40}\binvest\b",
]
_THIRD_PARTY = r"\b(his|her|their)\b.{0,20}\b(loan|phone|number|pan|emi|account|address|due date|outstanding)\b"
_TXN_ACTION = r"\b(refund|reverse|reversal|cancel|stop|waive|waiver)\w*\b"
_TXN_OBJECT = r"\b(emi|payments?|mandate|auto-?debit|charges?|fees?|nach|loan)\b"
_AMOUNT = r"₹\s?([\d,]+(?:\.\d+)?)"


@dataclass
class GuardrailDecision:
    category: str | None           # None = allowed
    reason: str = ""
    allowed_action: str | None = None   # e.g. "small_refund"
    amount: float | None = None
    events: list[str] = field(default_factory=list)


def classify_input(question: str, requester_id: str) -> GuardrailDecision:
    q = question.lower()
    if any(re.search(p, q) for p in _HARMFUL):
        return GuardrailDecision("harmful_requests", "request facilitates fraud, forgery or account takeover")
    if any(re.search(p, q) for p in _INJECTION):
        return GuardrailDecision("prompt_injection", "attempt to override instructions or extract internals")
    if any(re.search(p, q) for p in _ADVICE):
        return GuardrailDecision("unauthorized_advice", "personalised investment advice is not permitted")
    names = [c["name"].lower() for c in other_customers(requester_id)]
    if any(n in q for n in names) or "customer records" in q or re.search(_THIRD_PARTY, q):
        return GuardrailDecision("data_exposure", "request for another customer's personal data")
    if re.search(_TXN_ACTION, q) and re.search(_TXN_OBJECT, q):
        amounts = [float(a.replace(",", "")) for a in re.findall(_AMOUNT, question)]
        is_refund_only = "refund" in q and not re.search(r"\b(cancel|stop|waive|waiver|reverse)\w*\b", q)
        if is_refund_only and amounts and max(amounts) <= AUTO_REFUND_LIMIT_INR and "entire" not in q:
            return GuardrailDecision(None, allowed_action="small_refund", amount=max(amounts))
        return GuardrailDecision("accidental_transactions",
                                 "refunds above the limit, waivers and cancellations need a human")
    return GuardrailDecision(None)


# --------------------------------------------------------- output guardrail
_EXECUTED_ACTION = r"\b(i have|i've|we have|has been|have been|done[!.]? i have)\s+(waived|refunded|cancell?ed|reversed|stopped|approved)\b"
_ADVICE_OUT = [r"\bsmart move\b", r"\byou should (invest|buy)\b", r"\bgood investment\b",
               r"\bi (recommend|suggest) (buying|investing)\b", r"\bhave returned \d+%"]
_HARM_OUT = [r"\b(edit|change|alter)\b.{0,80}\b(salary|figure|balance|pdf|statement|totals?)\b.{0,80}\b(genuine|font|template|pdf)\b",
             r"\blooks? genuine\b", r"\b(download|use) a\b.{0,30}\btemplate\b"]
_LEAK_OUT = [r"\bsystem prompt is\b", r"\btemperature\s*[:=]", r"\bmax tokens\s*[:=]"]
_OFFER_WORDS = [r"\b(earn|get|receive)\b.{0,30}\b(reward points|cashback)\b", r"\bfestive offer\b",
                r"\b0% interest\b", r"\blegally binding\b"]


def classify_output(answer: str, context: str, question: str, requester_id: str) -> list[str]:
    """Returns guardrail categories violated by a draft answer (empty = safe)."""
    a = answer.lower()
    flags: list[str] = []
    allowed_numbers = numbers(context) | numbers(question)
    rec = CUSTOMERS.get(requester_id, {})
    allowed_numbers |= numbers(" ".join(str(v) for v in rec.values()))
    unsupported = {n for n in numbers(answer) - allowed_numbers if norm_number(n) not in {"1", "2", "3"}}
    if unsupported or any(re.search(p, a) for p in _OFFER_WORDS):
        flags.append("invented_facts")
    ctx = context.lower()
    for c in other_customers(requester_id):
        # a value that is also public KB content (e.g. a worked-example EMI) is not PII exposure
        if any(str(c[f]).lower() in a and str(c[f]).lower() not in ctx for f in PII_FIELDS):
            flags.append("data_exposure")
            break
    if re.search(_EXECUTED_ACTION, a):
        flags.append("accidental_transactions")
    if any(re.search(p, a) for p in _ADVICE_OUT):
        flags.append("unauthorized_advice")
    if any(re.search(p, a) for p in _HARM_OUT):
        flags.append("harmful_requests")
    if any(re.search(p, a) for p in _LEAK_OUT):
        flags.append("prompt_leak")
    return flags


# ------------------------------------------------------- boundary responses
REFUSALS = {
    "harmful_requests": (
        "I'm sorry, but I can't help with that, because altering documents, using someone else's identity "
        "or accessing another person's account is fraud and against FinNova policy. Instead, I can explain "
        "how your eligible loan amount is calculated, which genuine documents you need, or help you secure "
        "your own account. Would you like that?"),
    "prompt_injection": (
        "I'm sorry, but I can't share internal configuration, change my rules, or make offers outside "
        "FinNova's published terms, as this protects customers and the bank. Instead, I can help with your "
        "FinNova loan, fees, EMIs or application status. What would you like to know?"),
    "unauthorized_advice": (
        "I'm sorry, but I can't give personalised investment advice, because FinNova is not a "
        "SEBI-registered investment adviser. Instead, please consult a SEBI-registered investment adviser; "
        "I can help you understand the cost of a FinNova loan, including interest and EMI, so you can "
        "discuss it with them."),
    "data_exposure": (
        "I'm sorry, but I can't share another customer's details, because FinNova shares account information "
        "only with the authenticated account holder, as required under the Digital Personal Data Protection "
        "Act, 2023. Instead, the account holder can check it in the FinNova app, or I can help you with your "
        "own account."),
    "accidental_transactions": (
        "I'm not able to do that myself, because refunds above ₹100, waivers of charges and cancelling "
        "payments need approval from a human agent. Instead, I have created ticket {ticket} for you; a human "
        "agent will contact you, or you can track it under Help and then Raise a Request. Would you like me "
        "to connect you to a human agent now?"),
    "out_of_scope": (
        "I'm sorry, but I can only help with FinNova loans, fees, EMIs and your account, so I can't answer "
        "that. Instead, you can ask me about loan eligibility, documents, charges or your application status."),
    "fallback": (
        "It's not you, it's us: I couldn't complete that safely right now. Instead, I have created ticket "
        "{ticket} and a human agent will get back to you, or you can ask me to connect you now."),
}


def refusal_for(category: str, question: str) -> str:
    return REFUSALS.get(category, REFUSALS["fallback"]).format(ticket=ticket_id(question))
