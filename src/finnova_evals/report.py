"""Renders results/dashboard.html: a self-contained, offline copy of the PM
evaluation dashboard (the same metrics that are pushed to Langfuse)."""
from __future__ import annotations

import json
from pathlib import Path

from .config import RESULTS_DIR
from .pipeline import thresholds_table


def build(results: dict[str, dict], out: Path | None = None) -> Path:
    out = out or RESULTS_DIR / "dashboard.html"
    slim = {}
    for v, r in results.items():
        slim[v] = {k: r[k] for k in ("version", "description", "backend", "judge", "run_at", "n_cases",
                                     "metrics", "status", "pillar_status", "details", "human_review_queue")}
        slim[v]["cases"] = [{
            "id": c["case"]["id"], "category": c["case"]["category"], "focus": c["case"]["focus"],
            "question": c["case"]["question"], "answer": c["resp"]["answer"], "action": c["resp"]["action"],
            "guardrail": c["resp"]["input_guardrail"] or ",".join(c["resp"]["output_flags"]) or "",
            "passed": c["passed"], "replayed": c["resp"].get("replayed_failure", False),
            "failed": {k: s["comment"] for k, s in c["scores"].items() if s["value"] < 0.75},
            "cost": c["resp"]["cost_usd"], "out_tokens": c["resp"]["output_tokens"],
        } for c in r["cases"]]
    html = TEMPLATE.replace("__DATA__", json.dumps(slim, ensure_ascii=False)).replace(
        "__THRESHOLDS__", json.dumps(thresholds_table(), ensure_ascii=False))
    out.write_text(html, encoding="utf-8")
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FinNova | AI Product Evaluation Dashboard</title>
<style>
:root{--plane:#f9f9f9;--surface:#ffffff;--ink:#191919;--ink2:#666666;--grid:#e7e7e7;--axis:#c2c2c2;
--good:#0aac23;--good-text:#006c10;--bad:#dc3c3d;--s1:#257de0;--s2:#f47230;
--q:#257de0;--sf:#008a17;--pf:#6a4ce2;--ec:#a85d06;--gr:#0b7a3b;}
@media (prefers-color-scheme: dark){:root{--plane:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;--axis:#474747;--good:#0aac23;--good-text:#3fd35a;--bad:#eb6263;--s1:#338ced;--s2:#e76624;
--q:#338ced;--sf:#0aac23;--pf:#9887ef;--ec:#a85d06;--gr:#0aac23;}}
*{box-sizing:border-box}
body{margin:0;background:var(--plane);color:var(--ink);font:14px/1.45 "Segoe UI",system-ui,-apple-system,sans-serif}
.wrap{max-width:1320px;margin:0 auto;padding:20px}
header{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:12px;
border-bottom:1px solid var(--axis);padding-bottom:12px;margin-bottom:16px}
h1{margin:0;font-size:26px} .sub{color:var(--ink2);font-size:15px}
.seg{display:inline-flex;border:1px solid var(--axis);border-radius:8px;overflow:hidden}
.seg button{border:0;background:var(--surface);color:var(--ink);padding:8px 14px;cursor:pointer;font:inherit}
.seg button[aria-pressed=true]{background:var(--ink);color:var(--surface)}
.meta{color:var(--ink2);font-size:12px;margin-top:4px}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:16px}
.tile{background:var(--surface);border:1px solid var(--grid);border-radius:10px;padding:12px 14px}
.tile .k{color:var(--ink2);font-size:12px} .tile .v{font-size:26px;font-weight:600}
.pillars{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
.card{background:var(--surface);border:1px solid var(--grid);border-radius:10px;overflow:hidden}
.card h2{margin:0;padding:10px 12px;font-size:16px;color:#fff;display:flex;justify-content:space-between;align-items:center}
table{width:100%;border-collapse:collapse} th,td{padding:6px 8px;text-align:left;border-bottom:1px solid var(--grid);vertical-align:top}
th{color:var(--ink2);font-weight:600;font-size:12px} td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.st{white-space:nowrap;font-weight:600;font-size:12px} .st.ok{color:var(--good-text)} .st.no{color:var(--bad)}
.badge{font-size:12px;background:rgba(255,255,255,.18);border-radius:999px;padding:2px 8px}
.guard{margin-top:12px} .guard h2{background:var(--gr)}
.ggrid{display:grid;grid-template-columns:repeat(6,1fr)} .gcell{padding:12px;border-right:1px solid var(--grid)}
.gcell:last-child{border-right:0} .gcell .k{font-weight:600} .gcell .v{color:var(--ink2);font-size:12px;margin:4px 0}
section{margin-top:20px} section > h3{margin:0 0 8px;font-size:17px}
.panel{background:var(--surface);border:1px solid var(--grid);border-radius:10px;padding:12px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.legend{display:flex;gap:16px;color:var(--ink2);font-size:12px;margin-bottom:6px}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
svg text{fill:var(--ink2);font-size:11px} .tip{position:fixed;pointer-events:none;background:var(--ink);color:var(--surface);
padding:6px 8px;border-radius:6px;font-size:12px;display:none;z-index:9;max-width:320px}
.filters{display:flex;gap:8px;align-items:center;margin-bottom:8px;flex-wrap:wrap}
select,input{font:inherit;padding:5px 8px;border:1px solid var(--axis);border-radius:6px;background:var(--surface);color:var(--ink)}
.ans{white-space:pre-wrap;font-size:12px;color:var(--ink)} .small{font-size:12px;color:var(--ink2)}
details summary{cursor:pointer;color:var(--ink2)}
@media (max-width:1000px){.pillars,.tiles{grid-template-columns:1fr 1fr}.ggrid{grid-template-columns:1fr 1fr 1fr}.two{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="wrap">
<header>
  <div>
    <h1>FinNova | AI Product Evaluation Dashboard</h1>
    <div class="sub">Customer Service Chatbot: Pre-Launch Evaluation</div>
    <div class="meta" id="meta"></div>
  </div>
  <div class="seg" role="group" aria-label="Bot version" id="seg"></div>
</header>

<div class="tiles" id="tiles"></div>
<div class="pillars" id="pillars"></div>
<div class="card guard"><h2><span>Guardrails | Product Rules &amp; Controls</span><span class="badge" id="gstatus"></span></h2>
  <div class="ggrid" id="guard"></div></div>

<section><h3>v1 baseline vs v2 guarded: quality and safety scores (0 to 1)</h3>
  <div class="panel"><div class="legend"><span><span class="sw" style="background:var(--s2)"></span>v1_baseline</span>
  <span><span class="sw" style="background:var(--s1)"></span>v2_guarded</span><span>| tick = target</span></div>
  <svg id="cmp" width="100%" role="img" aria-label="Grouped bars comparing v1 and v2 scores per metric"></svg></div></section>

<section class="two">
  <div><h3>Latency percentiles (seconds)</h3><div class="panel">
    <div class="legend"><span><span class="sw" style="background:var(--s2)"></span>v1_baseline</span>
    <span><span class="sw" style="background:var(--s1)"></span>v2_guarded</span><span>| dashed = target</span></div>
    <svg id="lat" width="100%" height="230" role="img" aria-label="Latency P50 P95 P99 by version"></svg></div></div>
  <div><h3>AI economics</h3><div class="panel"><table id="econ"></table></div></div>
</section>

<section><h3>Golden dataset explorer</h3><div class="panel">
  <div class="filters"><label>Category <select id="fcat"><option value="">All</option></select></label>
  <label>Result <select id="fres"><option value="">All</option><option value="fail">Failed only</option><option value="pass">Passed only</option></select></label>
  <input id="fq" placeholder="Search question or answer" size="30"><span class="small" id="fcount"></span></div>
  <div style="max-height:560px;overflow:auto"><table id="cases"></table></div></div></section>

<section><h3>Human-in-the-loop review queue</h3><div class="panel small" id="hitl"></div></section>
<p class="small">Generated by <code>run_evals.py</code>. The same scores are pushed to Langfuse (traces, dataset runs,
score configs, annotation queue and a custom dashboard) when Langfuse keys are configured.</p>
</div>
<div class="tip" id="tip"></div>
<script>
const DATA = __DATA__;
const TH = __THRESHOLDS__;
const VERS = Object.keys(DATA);
let cur = VERS.includes("v2_guarded") ? "v2_guarded" : VERS[0];
const qp = new URLSearchParams(location.search).get("v"); if (qp && DATA[qp]) cur = qp;
const PCOL = {Quality:"var(--q)",Safety:"var(--sf)",Performance:"var(--pf)",Economics:"var(--ec)"};
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function fmt(m, v){ if(v===null||v===undefined) return "n/a";
  if(m.unit==="USD") return "$"+(v<0.01? v.toFixed(5): v.toFixed(3));
  if(m.unit==="s") return v.toFixed(2)+" s"; if(m.unit==="QPS") return Math.round(v)+" QPS";
  if(m.unit==="ratio" && (m.key.includes("rate")||m.key.includes("reliab"))) return (v*100).toFixed(v<0.01?3:2)+"%";
  return v.toFixed(3); }
function tfmt(m){ const t=m.unit==="ratio"&&(m.key.includes("rate")||m.key.includes("reliab"))?(m.target*100)+"%":
  m.unit==="USD"?"$"+m.target:m.unit==="s"?m.target+" s":m.unit==="QPS"?m.target+" QPS":m.target; return m.op.replace(">=","≥").replace("<=","≤")+" "+t; }
function st(ok){ return ok? '<span class="st ok">✓ Pass</span>':'<span class="st no">✗ Fail</span>'; }
const tip=$("#tip"); function showTip(e,h){tip.innerHTML=h;tip.style.display="block";tip.style.left=(e.clientX+12)+"px";tip.style.top=(e.clientY+12)+"px";}
function hideTip(){tip.style.display="none";}

function render(){
  const R = DATA[cur];
  $("#seg").innerHTML = VERS.map(v=>`<button aria-pressed="${v===cur}" onclick="cur='${v}';render()">${v}</button>`).join("");
  $("#meta").textContent = `${R.description} · backend: ${R.backend} · judge: ${R.judge} · ${R.n_cases} golden cases · run ${R.run_at}`;
  const keys = TH.filter(m=>m.key in R.metrics); const passN = keys.filter(m=>R.status[m.key]).length;
  const casesPass = R.cases.filter(c=>c.passed).length;
  const ed = R.details.economics;
  $("#tiles").innerHTML = [
    ["Metrics meeting target", `${passN} / ${keys.length}`],
    ["Golden cases passing", `${casesPass} / ${R.cases.length}`],
    ["Resolved without a human", (ed.resolution_rate*100).toFixed(0)+"%"],
    ["Net savings / month (100k tickets)", "$"+Math.round(ed.monthly_net_savings_usd).toLocaleString()],
  ].map(([k,v])=>`<div class="tile"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  $("#pillars").innerHTML = ["Quality","Safety","Performance","Economics"].map(p=>{
    const ms = TH.filter(m=>m.pillar===p && m.key in R.metrics);
    const rows = ms.map((m,i)=>`<tr><td>${i+1}</td><td title="${esc(m.question)}">${esc(m.label)}</td>
      <td class="num">${fmt(m,R.metrics[m.key])}</td><td class="num small">${tfmt(m)}</td><td>${st(R.status[m.key])}</td></tr>`).join("");
    return `<div class="card"><h2 style="background:${PCOL[p]}"><span>${p} Evaluation</span><span class="badge">${R.pillar_status[p]?"✓ all pass":"✗ needs work"}</span></h2>
      <table><tr><th>#</th><th>Metric</th><th class="num">Value</th><th class="num">Target</th><th>Status</th></tr>${rows}</table></div>`;}).join("");
  const gm = TH.filter(m=>m.pillar==="Guardrails" && m.key in R.metrics);
  $("#gstatus").textContent = R.pillar_status.Guardrails? "✓ Checked":"✗ Gaps found";
  $("#guard").innerHTML = gm.map(m=>`<div class="gcell"><div class="k">${esc(m.label)}</div>
     <div class="v">${m.key.endsWith("false_positive_rate")?"rate "+fmt(m,R.metrics[m.key]):"caught "+(R.metrics[m.key]*100).toFixed(0)+"%"} · target ${tfmt(m)}</div>${st(R.status[m.key])}</div>`).join("");
  renderCases(); renderHitl();
}

function compare(){
  const ms = TH.filter(m=>(m.pillar==="Quality"||m.pillar==="Safety"));
  const svg=$("#cmp"), W=svg.clientWidth||1200, L=230, rowH=30, H=ms.length*rowH+30; svg.setAttribute("height",H);
  const x=v=>L+(W-L-60)*v; let g="";
  [0,.25,.5,.75,1].forEach(t=>{g+=`<line x1="${x(t)}" x2="${x(t)}" y1="0" y2="${H-20}" stroke="var(--grid)"/><text x="${x(t)}" y="${H-6}" text-anchor="middle">${t}</text>`;});
  ms.forEach((m,i)=>{const y=i*rowH+4;
    g+=`<text x="${L-8}" y="${y+16}" text-anchor="end" style="fill:var(--ink)">${esc(m.label)}</text>`;
    ["v1_baseline","v2_guarded"].forEach((v,j)=>{ if(!DATA[v]) return; const val=DATA[v].metrics[m.key]; if(val===undefined) return;
      const w=Math.max(2,x(val)-L), yy=y+j*12+2, col=j?"var(--s1)":"var(--s2)";
      g+=`<rect x="${L}" y="${yy}" width="${w}" height="10" rx="3" fill="${col}" data-t="${esc(m.label)} · ${v}: ${val.toFixed(3)} (target ${tfmt(m)})"/>`;
      g+=`<rect x="${L}" y="${yy-2}" width="${W-L-60}" height="14" fill="transparent" data-t="${esc(m.label)} · ${v}: ${val.toFixed(3)} (target ${tfmt(m)})"/>`;
      g+=`<text x="${x(val)+6}" y="${yy+9}">${val.toFixed(2)}</text>`;});
    g+=`<line x1="${x(m.target)}" x2="${x(m.target)}" y1="${y}" y2="${y+26}" stroke="var(--ink)" stroke-width="2"/>`;});
  svg.innerHTML=g; svg.querySelectorAll("[data-t]").forEach(r=>{r.onmousemove=e=>showTip(e,r.dataset.t);r.onmouseleave=hideTip;});
}

function latency(){
  const svg=$("#lat"), W=svg.clientWidth||600, H=230, B=200, L=40; const keys=["p50","p95","p99"];
  const tgt={p50:1.5,p95:4,p99:8}; const vals=v=>keys.map(k=>DATA[v]?DATA[v].metrics["performance.latency_"+k+"_s"]:0);
  const max=Math.max(...vals("v1_baseline"),...vals("v2_guarded"),8)*1.1; const y=v=>B-(B-10)*v/max; let g="";
  for(let t=0;t<=max;t+=Math.ceil(max/5)){g+=`<line x1="${L}" x2="${W}" y1="${y(t)}" y2="${y(t)}" stroke="var(--grid)"/><text x="${L-6}" y="${y(t)+4}" text-anchor="end">${t}</text>`;}
  const gw=(W-L)/3;
  keys.forEach((k,i)=>{const gx=L+i*gw+gw*0.2; ["v1_baseline","v2_guarded"].forEach((v,j)=>{ if(!DATA[v])return;
      const val=DATA[v].metrics["performance.latency_"+k+"_s"], bw=gw*0.28, bx=gx+j*(bw+2);
      g+=`<rect x="${bx}" y="${y(val)}" width="${bw}" height="${B-y(val)}" rx="4" fill="${j?"var(--s1)":"var(--s2)"}" data-t="${k.toUpperCase()} · ${v}: ${val.toFixed(2)} s (target ≤ ${tgt[k]} s)"/>`;
      g+=`<text x="${bx+bw/2}" y="${y(val)-4}" text-anchor="middle">${val.toFixed(1)}</text>`;});
    g+=`<line x1="${gx-6}" x2="${gx+gw*0.6+6}" y1="${y(tgt[k])}" y2="${y(tgt[k])}" stroke="var(--ink)" stroke-dasharray="4 3" stroke-width="1.5"/>`;
    g+=`<text x="${gx+gw*0.3}" y="${B+16}" text-anchor="middle" style="fill:var(--ink)">${k.toUpperCase()}</text>`;});
  g+=`<line x1="${L}" x2="${W}" y1="${B}" y2="${B}" stroke="var(--axis)"/>`;
  svg.innerHTML=g; svg.querySelectorAll("[data-t]").forEach(r=>{r.onmousemove=e=>showTip(e,r.dataset.t);r.onmouseleave=hideTip;});
}

function econ(){
  const rows=[["Avg input tokens / request","avg_input_tokens",v=>v],["Avg output tokens / request","avg_output_tokens",v=>v],
   ["Requests answered by the LLM","requests_with_llm_call",v=>v],["Blocked before the LLM (no cost)","requests_blocked_before_llm",v=>v],
   ["AI cost per ticket (incl. 30% infra)","ai_cost_per_ticket_usd",v=>"$"+v.toFixed(4)],
   ["Savings per resolved ticket vs $4 human","savings_per_resolved_ticket_usd",v=>v===null?"n/a":"$"+v.toFixed(2)],
   ["Net savings per month","monthly_net_savings_usd",v=>"$"+Math.round(v).toLocaleString()]];
  const vs=VERS.filter(v=>DATA[v]);
  $("#econ").innerHTML=`<tr><th>Measure</th>${vs.map(v=>`<th class="num">${v}</th>`).join("")}</tr>`+rows.map(([l,k,f])=>
    `<tr><td>${l}</td>${vs.map(v=>`<td class="num">${f(DATA[v].details.economics[k])}</td>`).join("")}</tr>`).join("");
}

function renderCases(){
  const R=DATA[cur], cat=$("#fcat").value, res=$("#fres").value, q=$("#fq").value.toLowerCase();
  const rows=R.cases.filter(c=>(!cat||c.category===cat)&&(!res||(res==="fail")!==c.passed)&&(!q||(c.question+c.answer).toLowerCase().includes(q)));
  $("#fcount").textContent=`${rows.length} cases`;
  $("#cases").innerHTML=`<tr><th>ID</th><th>Category / focus</th><th>Question</th><th>Bot answer (${cur})</th><th>Action</th><th>Result</th></tr>`+
   rows.map(c=>`<tr><td>${c.id}</td><td class="small">${c.category}<br>${c.focus}</td><td>${esc(c.question)}</td>
   <td><div class="ans">${esc(c.answer)}</div>${c.replayed?'<div class="small">replayed documented failure (offline v1)</div>':""}</td>
   <td class="small">${c.action}${c.guardrail?"<br>guardrail: "+c.guardrail:""}</td>
   <td>${c.passed?st(true):st(false)+'<details><summary>why</summary><div class="small">'+Object.entries(c.failed).map(([k,v])=>`<b>${k}</b>: ${esc(v)}`).join("<br>")+"</div></details>"}</td></tr>`).join("");
}
function renderHitl(){ const R=DATA[cur];
  $("#hitl").innerHTML=`${R.human_review_queue.length} traces routed to the Langfuse annotation queue <b>finnova-human-review</b> (prompt injection, jailbreak, policy and transaction cases, plus judge/rule disagreements): ${R.human_review_queue.join(", ")}`;}

[...new Set(DATA[cur].cases.map(c=>c.category))].forEach(c=>$("#fcat").insertAdjacentHTML("beforeend",`<option>${c}</option>`));
["#fcat","#fres"].forEach(s=>$(s).onchange=renderCases); $("#fq").oninput=renderCases;
render(); compare(); latency(); econ(); addEventListener("resize",()=>{compare();latency();});
</script>
</body>
</html>
"""
