"""Render the request-triage analysis as a self-contained HTML dashboard."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Request triage — ECFS sandbox</title>
<style>
:root{--bg:#f5f6fa;--card:#fff;--ink:#1e293b;--muted:#64748b;--line:#e2e8f0;
  --accent:#4f46e5;--tech:#0ea5e9;--legal:#8b5cf6;--econ:#10b981;--sec:#ef4444;
  --spec:#f59e0b;--res:#14b8a6;--other:#64748b;--shadow:0 1px 2px rgba(15,23,42,.06),0 8px 24px rgba(15,23,42,.06)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
header{padding:24px 28px 0;background:linear-gradient(180deg,#fff,#fbfbfe);border-bottom:1px solid var(--line)}
.kicker{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--accent);font-weight:700}
h1{font-size:24px;margin:6px 0 4px;letter-spacing:-.01em}
.sub{color:var(--muted);max-width:960px}
.stats{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
.stat{background:#fff;border:1px solid var(--line);border-radius:12px;padding:8px 12px;min-width:86px;box-shadow:var(--shadow)}
.stat .n{font-size:20px;font-weight:750;letter-spacing:-.02em}
.stat .l{font-size:10.5px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}
nav.tabs{display:flex;gap:4px;margin-top:18px;flex-wrap:wrap}
.tab-btn{background:transparent;border:0;border-bottom:2px solid transparent;color:var(--muted);
  padding:10px 14px;font-weight:600;border-radius:8px 8px 0 0;cursor:pointer}
.tab-btn:hover{color:var(--ink);background:#f1f5f9}
.tab-btn.active{color:var(--accent);border-bottom-color:var(--accent);background:#fff}
main{max-width:1540px;margin:0 auto;padding:22px 28px 70px}
.tab{display:none}.tab.active{display:block}
.panel{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);
  padding:18px;margin-bottom:18px}
.panel h2{font-size:17px;margin:0 0 10px}
.panel h3{font-size:13px;margin:16px 0 6px;color:#334155}
.two{display:grid;grid-template-columns:1.1fr .9fr;gap:18px}
@media(max-width:1100px){.two{grid-template-columns:1fr}}
.bars{display:flex;flex-direction:column;gap:4px}
.bar-row{display:grid;grid-template-columns:210px 1fr 44px;gap:10px;align-items:center;
  padding:3px 6px;border-radius:6px;cursor:pointer}
.bar-row:hover{background:#f8fafc}
.bar-name{font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar-name b{font-weight:700}
.bar-track{background:#f1f5f9;border-radius:999px;height:16px;overflow:hidden}
.bar-fill{height:100%;border-radius:999px;min-width:2px}
.bar-n{text-align:right;font-size:12px;font-weight:700;color:#334155}
.legend{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}
.lg{display:flex;align-items:center;gap:5px;font-size:11.5px;color:#475569}
.dot{width:10px;height:10px;border-radius:50%}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#f8fafc;font-size:10.5px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
tr:last-child td{border-bottom:0}
.heat td{text-align:center;font-weight:700;font-size:11px;border:1px solid #fff;border-radius:3px}
.heat th{font-size:10px;text-align:center}
.heat .rowh{text-align:left;white-space:nowrap;font-size:11.5px;font-weight:600;background:#fff}
.para-grid{display:grid;grid-template-columns:repeat(17,1fr);gap:4px}
.para-cell{aspect-ratio:1.4;border-radius:5px;display:flex;flex-direction:column;align-items:center;justify-content:center;
  font-size:9.5px;color:#334155;cursor:pointer;border:1px solid #fff}
.para-cell b{font-size:11px}
.para-cell:hover{outline:2px solid var(--accent)}
.issue-card{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);
  padding:14px;margin-bottom:12px}
.issue-card h3{font-size:14px;margin:0 0 4px}
.issue-meta{font-size:11.5px;color:var(--muted);display:flex;gap:12px;flex-wrap:wrap;margin-bottom:8px}
.chip{display:inline-block;font-size:10.5px;font-weight:700;border-radius:999px;padding:2px 8px;background:#eef2ff;color:#4338ca;margin:2px 4px 2px 0}
.req{font-size:12.5px;padding:6px 0;border-bottom:1px dashed var(--line)}
.req:last-child{border-bottom:0}
.req .q{color:#475569;font-size:11.5px;margin-top:2px}
.filters{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}
select,input[type=text]{padding:8px 10px;border:1px solid var(--line);border-radius:9px;font:inherit;background:#fff}
input[type=text]{min-width:240px}
.muted{color:var(--muted)}.small{font-size:12px}
.badge{display:inline-block;font-size:10px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;
  border-radius:6px;padding:2px 6px;background:#eef2ff;color:#4338ca;margin-right:6px}
.learn li{margin:8px 0}
.learn b{color:#0f172a}
.empty{color:var(--muted);font-style:italic;padding:12px;background:#f8fafc;border-radius:10px}
code{background:#f1f5f9;border-radius:5px;padding:1px 5px;font-size:12px}
</style></head>
<body>
<header>
  <div class="kicker">__KICKER__</div>
  <h1>__TITLE__</h1>
  <p class="sub">Each request for comment/question in the document, mapped to the issue spine.
  The spine is a paragraph/section-level partition; the interesting signal is how unevenly
  requests concentrate within it, and where a paragraph carries more than one issue.</p>
  <div class="stats" id="stats"></div>
  <nav class="tabs" id="tabs">
    <button class="tab-btn active" data-tab="map">Coagulation map</button>
    <button class="tab-btn" data-tab="issues">Issues</button>
    <button class="tab-btn" data-tab="requests">Requests</button>
    <button class="tab-btn" data-tab="learn">What we learned</button>
  </nav>
</header>
<main>
  <section id="map" class="tab active">
    <div class="panel"><h2>Requests per issue</h2>
      <p class="sub">Bar length = mapped requests. Click an issue to filter the request table.</p>
      <div class="bars" id="bars"></div>
      <div class="legend" id="legend"></div>
    </div>
    <div class="two">
      <div class="panel"><h2>Issue × question type</h2>
        <p class="sub">Where each issue's requests sit: technical, legal, economic, security, etc.
        Click a cell to filter.</p>
        <div id="heat"></div>
      </div>
      <div class="panel"><h2>Paragraph density</h2>
        <p class="sub">Paragraph → number of extracted requests. The densest paragraphs
        carry most of the asks.</p>
        <div class="para-grid" id="paras"></div>
      </div>
    </div>
    <div class="panel"><h2>Multi-issue requests</h2>
      <p class="sub">Only a handful of requests genuinely span issues. Most coagulate
      hierarchically under one issue.</p>
      <div id="multi"></div>
    </div>
  </section>

  <section id="issues" class="tab">
    <div class="panel"><h2>Issue dossiers</h2>
      <p class="sub">One card per issue, with its mapped requests and type mix.</p>
      <div class="filters">
        <input type="text" id="issueSearch" placeholder="Filter issues…">
      </div>
      <div id="issueCards"></div>
    </div>
  </section>

  <section id="requests" class="tab">
    <div class="panel"><h2>Request inventory</h2>
      <div class="filters">
        <select id="fIssue"></select>
        <select id="fType"></select>
        <select id="fPara"></select>
        <input type="text" id="fSearch" placeholder="Search requests, quotes, topics…">
        <span class="muted small" id="reqCount"></span>
      </div>
      <div id="reqTable"></div>
    </div>
  </section>

  <section id="learn" class="tab">
    <div class="panel"><h2>What we learned</h2>
      <ul class="learn">__LEARNINGS__</ul>
    </div>
    <div class="panel"><h2>Modeling recommendation</h2>
      <p>Model the request, not just the issue:</p>
      <pre style="background:#0f172a;color:#e2e8f0;border-radius:12px;padding:14px;overflow:auto;font-size:12px">(RequestForComment {id, text, modality, question_type})
  -[:IN_PARAGRAPH]-> (Paragraph {document_id, para, page})
  -[:ASKS_ABOUT {confidence, review_status}]-> (Issue)
(Issue)-[:ASKED_IN]-> (Paragraph)
(Issue)-[:COVERS_PARAGRAPH {start, end}]-> (Paragraph)      // section-ranged
(Issue)-[:PART_OF]-> (IssueTheme)
(RequestForComment)-[:RESPONDS_TO]-> (RequestForComment)    // reply/ex parte</pre>
      <p class="sub">Keep <code>Issue</code> as the stable cross-document anchor. Treat
      the request as the unit of triage and the paragraph as the provenance bridge.
      At corpus scale, the same model lets you ask which requests drew comments,
      which were ignored, and how reply/ex parte filings cluster around them.</p>
    </div>
  </section>
</main>
<script>
const DATA = __DATA_JSON__;
const S = DATA.summary;
const CAT_COLOR = {technology:'#0ea5e9', technical:'#0ea5e9', legal:'#8b5cf6',
  economic:'#10b981', national_security:'#ef4444', spectrum:'#f59e0b',
  resilience:'#14b8a6', interference:'#f97316', public_safety:'#ec4899',
  procedural:'#64748b', scope:'#14b8a6', other:'#64748b'};
const TYPE_COLOR = {technical:'#0ea5e9', legal:'#8b5cf6', economic:'#10b981',
  security:'#ef4444', public_safety:'#ec4899', scope:'#f59e0b',
  implementation:'#14b8a6', policy:'#6366f1', definition:'#a855f7',
  procedural:'#64748b', other:'#94a3b8'};
const issueById = Object.fromEntries(S.issues.map(i=>[i.issue_id,i]));
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function fmt(n){return (n==null?0:n).toLocaleString();}

function stats(){
  document.getElementById('stats').innerHTML = [
    ['requests',S.n_requests],['issues',S.n_issues],['multi-issue',S.n_multi],
    ['orphans',S.n_orphan],['issues w/ reqs',S.n_issues_with_requests],
    ['paragraph-anchored',S.anchors.paragraph||0],['avg / issue',S.avg_per_issue],
  ].map(([l,n])=>`<div class="stat"><div class="n">${fmt(n)}</div><div class="l">${l}</div></div>`).join('');
}
function tab(name){
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.toggle('active',b.dataset.tab===name));
  document.querySelectorAll('.tab').forEach(s=>s.classList.toggle('active',s.id===name));
  window.scrollTo({top:0,behavior:'smooth'});
}
document.getElementById('tabs').addEventListener('click',e=>{
  const b=e.target.closest('.tab-btn'); if(b) tab(b.dataset.tab);
});

function renderBars(){
  const max=Math.max(...S.issues.map(i=>i.total),1);
  document.getElementById('bars').innerHTML = S.issues.map(i=>{
    const c=CAT_COLOR[i.category]||'#64748b';
    const w=Math.max(2,100*i.total/max);
    return `<div class="bar-row" data-issue="${esc(i.issue_id)}">
      <div class="bar-name"><b>${esc(i.issue_id.replace('25-110:',''))}</b> ${esc(i.name)}</div>
      <div class="bar-track"><div class="bar-fill" style="width:${w}%;background:${c}"></div></div>
      <div class="bar-n">${i.total}</div></div>`;
  }).join('');
  document.querySelectorAll('.bar-row').forEach(r=>r.addEventListener('click',()=>{
    setFilter('issue',r.dataset.issue); tab('requests');
  }));
  const cats=[...new Set(S.issues.map(i=>i.category))].sort();
  document.getElementById('legend').innerHTML=cats.map(c=>
    `<span class="lg"><span class="dot" style="background:${CAT_COLOR[c]||'#64748b'}"></span>${esc(c)}</span>`).join('');
}

function renderHeat(){
  const types=['technical','legal','economic','security','public_safety','scope','implementation','policy','definition','procedural','other'];
  const max=Math.max(1,...S.issues.flatMap(i=>types.map(t=>i.types[t]||0)));
  let h='<table class="heat"><thead><tr><th style="text-align:left">Issue</th>'+
    types.map(t=>`<th>${t.slice(0,5)}</th>`).join('')+'</tr></thead><tbody>';
  for(const i of S.issues){
    h+=`<tr><td class="rowh">${esc(i.issue_id.replace('25-110:',''))}</td>`;
    for(const t of types){
      const n=i.types[t]||0;
      const a=n?Math.max(.16,.85*n/max):0;
      h+=`<td data-issue="${esc(i.issue_id)}" data-type="${esc(t)}" style="background:rgba(79,70,229,${a});color:${a>.55?'#fff':'#334155'};cursor:${n?'pointer':'default'}">${n||''}</td>`;
    }
    h+='</tr>';
  }
  document.getElementById('heat').innerHTML=h+'</tbody></table>';
  document.querySelectorAll('#heat td[data-issue]').forEach(td=>{
    if(td.textContent.trim()) td.addEventListener('click',()=>{
      setFilter('issue',td.dataset.issue); setFilter('type',td.dataset.type); tab('requests');
    });
  });
}

function renderParas(){
  const counts={};
  DATA.requests.forEach(r=>counts[r.para]=(counts[r.para]||0)+1);
  const max=Math.max(1,...Object.values(counts));
  let h='';
  const maxPara=Math.max(1,...DATA.requests.map(r=>r.para));
  for(let p=1;p<=maxPara;p++){
    const n=counts[p]||0;
    const a=n?Math.max(.12,.9*n/max):0.04;
    h+=`<div class="para-cell" data-para="${p}" style="background:rgba(14,165,233,${a});color:${a>.55?'#fff':'#334155'}" title="¶${p}: ${n} requests">
      <b>${p}</b><span>${n||''}</span></div>`;
  }
  document.getElementById('paras').innerHTML=h;
  document.querySelectorAll('.para-cell').forEach(c=>c.addEventListener('click',()=>{
    setFilter('para',c.dataset.para); tab('requests');
  }));
}

function renderMulti(){
  const m=DATA.requests.filter(r=>r.multi_issue);
  if(!m.length){document.getElementById('multi').innerHTML='<div class="empty">None.</div>';return;}
  document.getElementById('multi').innerHTML=m.map(r=>{
    const cands=(r.candidates||[]).map(c=>`${c.issue_id.replace('25-110:','')} (${c.score.toFixed(2)})`).join(' · ');
    return `<div class="req"><span class="badge">${esc(r.id)}</span>¶${esc(r.para)} ${esc(r.text)}
      <div class="q"><b>${esc(cands)}</b> — “${esc(r.quote.slice(0,260))}”</div></div>`;
  }).join('');
}

function renderIssues(){
  const q=(document.getElementById('issueSearch').value||'').toLowerCase();
  const cards=S.issues.filter(i=>!q||(i.issue_id+' '+i.name+' '+i.category).toLowerCase().includes(q));
  document.getElementById('issueCards').innerHTML=cards.map(i=>{
    const reqs=DATA.requests.filter(r=>r.primary_issue===i.issue_id);
    const types=Object.entries(i.types).sort((a,b)=>b[1]-a[1]).slice(0,6)
      .map(([t,n])=>`<span class="chip" style="background:${(TYPE_COLOR[t]||'#94a3b8')}22;color:${TYPE_COLOR[t]||'#64748b'}">${esc(t)} ${n}</span>`).join('');
    return `<div class="issue-card">
      <h3>${esc(i.issue_id)} — ${esc(i.name)}</h3>
      <div class="issue-meta"><span>${i.para_start&&i.para_end&&i.para_start!==i.para_end?`¶${i.para_start}–${i.para_end}`:`¶${i.noi_para}`}</span><span>${esc(i.category)}</span>
        <span>${i.total} requests (${i.primary} primary)</span></div>
      <div>${types}</div>
      ${reqs.map(r=>`<div class="req"><span class="badge">${esc(r.question_type)}</span>${esc(r.text)}
        <div class="q">“${esc(r.quote.slice(0,240))}”</div></div>`).join('')}
    </div>`;
  }).join('');
}
document.getElementById('issueSearch').addEventListener('input',renderIssues);

let FILTER={issue:'all',type:'all',para:'all',q:''};
function setFilter(k,v){FILTER[k]=v;
  const el={issue:'fIssue',type:'fType',para:'fPara'}[k];
  if(el){const s=document.getElementById(el); if(s) s.value=v;}
  renderRequests();
}
function fillFilters(){
  const fi=document.getElementById('fIssue');
  fi.innerHTML='<option value="all">All issues</option>'+S.issues.map(i=>
    `<option value="${esc(i.issue_id)}">${esc(i.issue_id.replace('25-110:',''))} ${esc(i.name.slice(0,44))}</option>`).join('');
  const ft=document.getElementById('fType');
  ft.innerHTML='<option value="all">All question types</option>'+
    Object.keys(S.question_types).map(t=>`<option value="${esc(t)}">${esc(t)}</option>`).join('');
  const fp=document.getElementById('fPara');
  const paras=[...new Set(DATA.requests.map(r=>r.para))].sort((a,b)=>a-b);
  fp.innerHTML='<option value="all">All paragraphs</option>'+paras.map(p=>`<option value="${p}">¶${p}</option>`).join('');
  fi.addEventListener('change',e=>{FILTER.issue=e.target.value;renderRequests();});
  ft.addEventListener('change',e=>{FILTER.type=e.target.value;renderRequests();});
  fp.addEventListener('change',e=>{FILTER.para=e.target.value;renderRequests();});
  document.getElementById('fSearch').addEventListener('input',e=>{FILTER.q=e.target.value;renderRequests();});
}
function renderRequests(){
  const q=FILTER.q.toLowerCase();
  const rows=DATA.requests.filter(r=>
    (FILTER.issue==='all'||r.primary_issue===FILTER.issue) &&
    (FILTER.type==='all'||r.question_type===FILTER.type) &&
    (FILTER.para==='all'||String(r.para)===String(FILTER.para)) &&
    (!q||[r.id,r.text,r.quote,r.primary_issue,(r.topics||[]).join(' ')].join(' ').toLowerCase().includes(q)));
  document.getElementById('reqCount').textContent=`${rows.length} of ${DATA.requests.length} requests`;
  if(!rows.length){document.getElementById('reqTable').innerHTML='<div class="empty">No requests match.</div>';return;}
  let h='<table><thead><tr><th>ID</th><th>¶</th><th>Type</th><th>Modality</th><th>Issue</th><th>Request</th><th>Quote</th></tr></thead><tbody>';
  for(const r of rows){
    h+=`<tr><td>${esc(r.id)}</td><td>${esc(r.para)}</td>
      <td><span class="badge">${esc(r.question_type)}</span></td><td>${esc(r.modality)}</td>
      <td>${esc(r.primary_issue.replace('25-110:',''))}${r.multi_issue?' <span class="muted">(multi)</span>':''}</td>
      <td>${esc(r.text)}</td><td class="muted">${esc(r.quote.slice(0,220))}</td></tr>`;
  }
  document.getElementById('reqTable').innerHTML=h+'</tbody></table>';
}

stats(); renderBars(); renderHeat(); renderParas(); renderMulti();
fillFilters(); renderIssues(); renderRequests();
const initialTab=(location.hash||'').replace('#','')||new URLSearchParams(location.search).get('tab');
if(initialTab) tab(initialTab);
</script>
</body></html>
"""


def build(triage: dict, *, kicker: str = "Request triage · NOI 25-110", title: str | None = None) -> str:
    s = triage["summary"]
    reqs = triage["requests"]
    issues = s["issues"]
    by_id = {i["issue_id"]: i for i in issues}

    # computed learnings
    n = s["n_requests"]
    anchored = s["anchors"].get("paragraph", 0)
    unanchored = n - anchored
    bins = Counter()
    for i in issues:
        t = i["total"]
        bins["1" if t == 1 else "2–3" if t <= 3 else "4–6" if t <= 6 else "7+"] += 1
    one_clause = (f"; {bins.get('1',0)} carry exactly one"
                  if bins.get("1",0) else "")
    top = issues[:4]
    top_txt = ", ".join(f"{i['issue_id'].replace('25-110:','')} ({i['total']})" for i in top)
    cats = Counter()
    for i in issues:
        cats[i["category"]] += i["total"]
    cat_txt = ", ".join(f"{k} {v}" for k, v in cats.most_common())
    types = s["question_types"]
    type_txt = ", ".join(f"{k} {v}" for k, v in list(types.items())[:6])
    overloaded = s["overloaded_paragraphs"][:5]
    over_txt = ", ".join(f"¶{p['para']} ({p['count']})" for p in overloaded)
    multi = [r for r in reqs if r["multi_issue"]]
    multi_txt = "; ".join(
        f"{r['id']} ¶{r['para']} → " + " / ".join(
            c["issue_id"].replace("25-110:", "") for c in r["candidates"][:2])
        for r in multi)
    one_issue = [i for i in issues if i["total"] == 1]
    one_txt = ", ".join(i["issue_id"].replace("25-110:", "") for i in one_issue)
    hub = top[0]
    hub_short = hub["issue_id"].replace("25-110:", "")
    top_para = overloaded[0] if overloaded else {"para": "—", "count": 0}

    restatement_hub = next((i for i in issues if "Objectives" in i["name"]
                            and i["total"] >= 10), None)
    restatement_bullet = "" if not restatement_hub else (
        f'<li><b>IRFA restatements can double-count proposals.</b> '
        f'{restatement_hub["issue_id"]} ({restatement_hub["name"]}) carries '
        f'{restatement_hub["total"]} requests, many of them restating proposed '
        f'rules from earlier sections (e.g. an IRFA summary paragraph restates the '
        f'proceeding). Add a RESTATES/SUMMARIZES edge or dedupe by rule target; do '
        f'not count the IRFA summary as new asks.</li>')

    learnings = f"""
      <li><b>{anchored}/{n} requests ({100*anchored/n:.1f}%) sit in a paragraph the issue spine
        already anchors.</b> The spine is a good <i>paragraph/section-level</i> partition; only
        {unanchored} requests needed embedding-only mapping. This is the key modeling
        asset: <code>Issue -ASKED_IN-> Paragraph</code> should be first-class.</li>
      <li><b>The spine is not a uniform unit.</b> {bins.get('7+',0)} issues carry 7+ requests,
        {bins.get('4–6',0)} carry 4–6, {bins.get('2–3',0)} carry 2–3{one_clause}.
        The top four — {top_txt} — take a large share of the document.</li>
      <li><b>One issue can be a hub of sub-questions.</b> {hub_short} ({hub['name']})
        alone coagulates {hub['total']} requests. A single Issue node hides that
        structure; this is the case for a SubIssue/QuestionGroup layer.</li>
      {restatement_bullet}
      <li><b>Multi-issue is rare, not the norm.</b> Only {s['n_multi']}/{n} requests
        ({100*s['n_multi']/n:.1f}%) genuinely span issues: {multi_txt or 'none'}.
        The graph should be hierarchical with optional cross-links, not a dense
        issue co-occurrence web.</li>
      <li><b>Paragraph ≠ issue.</b> A shared paragraph or section can carry more than
        one issue, and a section-range issue can cover many paragraphs. The relation is
        many-to-many even when the multi-issue rate is low.</li>
      <li><b>Request pressure is concentrated in a few paragraphs.</b> The densest are
        {over_txt}. ¶{top_para['para']} alone has {top_para['count']} requests; the long
        tail is one-request paragraphs.</li>
      <li><b>Question type is missing from the spine.</b> Extracted types:
        {type_txt}. The spine has a single category per issue; it does not encode
        whether a request is technical, legal, economic, security, or procedural.
        That mix is exactly what a triage model needs.</li>
      <li><b>Category weight is skewed.</b> By mapped requests: {cat_txt}. The
        largest category is {cats.most_common(1)[0][0]}; the request density is not
        proportional to the category taxonomy.</li>
      <li><b>The loop mattered.</b> A pure embedding pass over-assigned and inflated
        totals; making the document's paragraph/section anchor authoritative produced
        this clean distribution. Lesson: use the document's own structure as a prior
        before embedding similarity.</li>
      <li><b>For corpus scale:</b> every NOI/NPRM should emit a request inventory, not
        just an issue spine. Requests become the comparable unit across comments,
        replies, and ex parte filings; issues stay the stable cross-document anchor.</li>
    """

    data_json = json.dumps(triage, ensure_ascii=False).replace("</", "<\\/")
    if title is None:
        title = f"How {s['n_requests']} requests coagulate around {s['n_issues']} issues"
    return (TEMPLATE.replace("__DATA_JSON__", data_json)
            .replace("__LEARNINGS__", learnings)
            .replace("__KICKER__", kicker)
            .replace("__TITLE__", title))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--triage", default="/mnt/data/_ECFS_/sandbox/triage-25-110/triage.json")
    ap.add_argument("--out", default="/home/eric/Desktop/ecfs-noi-request-triage.html")
    ap.add_argument("--kicker", default="Request triage · NOI 25-110")
    ap.add_argument("--title", default=None)
    args = ap.parse_args()
    triage = json.loads(Path(args.triage).read_text())
    Path(args.out).write_text(build(triage, kicker=args.kicker, title=args.title))
    print(f"wrote {args.out} ({Path(args.out).stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()