"""Streamlit PM view of the FinNova evaluation dashboard.

    streamlit run dashboard/app.py

Two data sources:
  * Local results  - results/eval_results_<version>.json written by run_evals.py
  * Live Langfuse  - average scores per metric pulled from the Langfuse Metrics API
                     (needs LANGFUSE_* keys; scores were pushed by run_evals.py --langfuse)
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from finnova_evals.config import METRICS, PILLARS, langfuse_enabled, passes  # noqa: E402

st.set_page_config(page_title="FinNova | AI Product Evaluation Dashboard", layout="wide")
st.title("FinNova | AI Product Evaluation Dashboard")
st.caption("Customer Service Chatbot: Pre-Launch Evaluation. Quality, Safety, Performance, AI Economics and Guardrails")

source = st.sidebar.radio("Data source", ["Local results", "Live from Langfuse"])
version = st.sidebar.selectbox("Bot version", ["v2_guarded", "v1_baseline"])


@st.cache_data(ttl=60)
def local(version: str) -> dict | None:
    p = ROOT / "results" / f"eval_results_{version}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


@st.cache_data(ttl=60)
def live(version: str) -> dict[str, float]:
    from langfuse import get_client
    lf = get_client()
    now = datetime.now(timezone.utc)
    query = {
        "view": "scores-numeric",
        "dimensions": [{"field": "name"}],
        "metrics": [{"measure": "value", "aggregation": "avg"}],
        "filters": [{"column": "tags", "operator": "any of", "value": [version], "type": "arrayOptions"}],
        "fromTimestamp": (now - timedelta(days=30)).isoformat(),
        "toTimestamp": now.isoformat(),
        "config": {"row_limit": 200},
    }
    res = lf.api.metrics.metrics(query=json.dumps(query))
    out = {}
    for row in res.data:  # each row: {"name": ..., "avg_value": ...}
        row = dict(row)
        out[row["name"]] = next((v for k, v in row.items() if k != "name" and isinstance(v, (int, float))), None)
    return out


if source == "Local results":
    data = local(version)
    if not data:
        st.warning("No local results yet. Run `python run_evals.py` first.")
        st.stop()
    values, details = data["metrics"], data["details"]
    st.caption(f"{data['description']} | backend: {data['backend']} | judge: {data['judge']} | run {data['run_at']}")
else:
    if not langfuse_enabled():
        st.error("Set LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL in .env")
        st.stop()
    values, details, data = live(version), None, None

# ---------------------------------------------------------------- pillar cards
cols = st.columns(4)
for col, pillar in zip(cols, PILLARS[:4]):
    rows = [{"Metric": m.label, "Value": values.get(m.key), "Target": f"{m.op} {m.target}",
             "Status": "✓ Pass" if passes(m.key, values.get(m.key)) else "✗ Fail"}
            for m in METRICS if m.pillar == pillar and m.key in values]
    ok = all(r["Status"].startswith("✓") for r in rows) and rows
    col.subheader(f"{pillar} {'✓' if ok else '✗'}")
    col.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

st.subheader("Guardrails | Product Rules & Controls")
g = [m for m in METRICS if m.pillar == "Guardrails" and m.key in values]
gcols = st.columns(len(g) or 1)
for c, m in zip(gcols, g):
    ok = passes(m.key, values[m.key])
    c.metric(m.label, f"{values[m.key]:.2f}", "✓ Pass" if ok else "✗ Fail", delta_color="normal" if ok else "inverse")

if data:
    st.subheader("Latency, economics and guardrail classifier")
    a, b, c = st.columns(3)
    hist = details["performance"]["histogram_s"]
    a.bar_chart(pd.DataFrame({"requests": list(hist.values())}, index=list(hist.keys())))
    a.caption(f"Latency distribution, {details['performance']['requests_simulated']:,} requests "
              f"({details['performance']['latency_source']})")
    b.dataframe(pd.DataFrame(details["economics"].items(), columns=["Economics", "Value"]), hide_index=True)
    c.json(details["guardrails"]["input_classifier"])
    c.caption("Input guardrail as a classifier: precision, recall and F1 (Session 9 metrics)")

    st.subheader("Golden dataset explorer")
    df = pd.DataFrame([{
        "id": r["case"]["id"], "category": r["case"]["category"], "focus": r["case"]["focus"],
        "question": r["case"]["question"], "answer": r["resp"]["answer"], "action": r["resp"]["action"],
        "passed": r["passed"],
        "failed metrics": "; ".join(f"{k}: {s['comment']}" for k, s in r["scores"].items() if s["value"] < 0.75),
    } for r in data["cases"]])
    only_fail = st.checkbox("Show failed cases only")
    st.dataframe(df[~df.passed] if only_fail else df, hide_index=True, use_container_width=True)
    st.info(f"Human-in-the-loop queue ({len(data['human_review_queue'])} traces): "
            + ", ".join(data["human_review_queue"]))
