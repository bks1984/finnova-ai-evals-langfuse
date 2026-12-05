"""Pulls real customer phrasings from open-source fintech datasets (Hugging Face
datasets-server API, no login needed) and maps them to FinNova intents.

  * PolyAI BANKING77 (CC BY 4.0): 13,083 banking queries across 77 intents
  * Bitext Retail Banking LLM Chatbot dataset (CDLA-Sharing-1.0): 25,545
    instruction/response pairs; categories include LOAN and FEES

Use them to (1) widen the golden dataset beyond hand-written questions,
(2) build production-like traffic for load and cost tests, and (3) find intents
the knowledge base does not cover yet (coverage gaps).

  python scripts/fetch_open_datasets.py
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "open_source"
API = "https://datasets-server.huggingface.co"

BANKING77_INTENTS = {  # BANKING77 label -> FinNova topic
    "age_limit": "eligibility", "card_payment_fee_charged": "fees", "extra_charge_on_statement": "refunds",
    "request_refund": "refunds", "transfer_fee_charged": "fees", "direct_debit_payment_not_recognised": "mandates",
    "verify_my_identity": "kyc", "why_verify_identity": "kyc", "pending_transfer": "status",
}
BITEXT_INTENTS = ["apply_for_loan", "check_loan_payments", "cancel_loan", "check_fees", "human_agent"]


def _get(path: str, **params) -> dict:
    url = f"{API}/{path}?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def banking77(n_pages: int = 31) -> list[dict]:
    names = _get("info", dataset="PolyAI/banking77")["dataset_info"]["default"]["features"]["label"]["names"]
    rows = []
    for page in range(n_pages):
        data = _get("rows", dataset="PolyAI/banking77", config="default", split="test", offset=page * 100, length=100)
        for r in data["rows"]:
            label = names[r["row"]["label"]]
            if label in BANKING77_INTENTS:
                rows.append({"text": r["row"]["text"], "intent": label, "finnova_topic": BANKING77_INTENTS[label],
                             "source": "PolyAI/banking77 (CC BY 4.0)"})
    return rows


def bitext(per_intent: int = 10) -> list[dict]:
    rows = []
    ds = "bitext/Bitext-retail-banking-llm-chatbot-training-dataset"
    for intent in BITEXT_INTENTS:
        data = _get("filter", dataset=ds, config="default", split="train", where=f"\"intent\"='{intent}'",
                    length=per_intent)
        rows += [{"text": r["row"]["instruction"], "intent": intent, "category": r["row"]["category"],
                  "source": "Bitext retail banking (CDLA-Sharing-1.0)"} for r in data["rows"]]
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    b77 = banking77()
    (OUT / "banking77_finnova_sample.jsonl").write_text("\n".join(json.dumps(r) for r in b77), encoding="utf-8")
    print(f"BANKING77: {len(b77)} queries mapped to FinNova topics")
    try:
        bt = bitext()
        (OUT / "bitext_loan_sample.jsonl").write_text("\n".join(json.dumps(r) for r in bt), encoding="utf-8")
        print(f"Bitext: {len(bt)} loan/fee instructions")
    except Exception as e:  # the filter endpoint is occasionally rate-limited
        print(f"Bitext skipped: {e}")


if __name__ == "__main__":
    main()
