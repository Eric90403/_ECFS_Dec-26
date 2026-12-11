"""Render the sandbox freewheel graph as a self-contained interactive HTML."""
from __future__ import annotations

import json
from pathlib import Path

TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Freewheel Entity Graph — ECFS sandbox</title>
<style>
:root{
  --bg:#f5f6fa; --card:#ffffff; --ink:#1e293b; --muted:#64748b;
  --line:#e2e8f0; --accent:#4f46e5; --accent2:#0ea5e9;
  --claim:#f59e0b; --assume:#ef4444; --topic:#8b5cf6;
  --shadow:0 1px 2px rgba(15,23,42,.06),0 8px 24px rgba(15,23,42,.06);
}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);
  font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
h1,h2,h3{margin:0;line-height:1.25}
button{font:inherit;cursor:pointer}
header{padding:22px 28px 0;background:linear-gradient(180deg,#ffffff 0%,#fbfbfe 100%);
  border-bottom:1px solid var(--line)}
.hdr{display:flex;gap:28px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap}
.kicker{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--accent);
  font-weight:700;margin-bottom:6px}
h1{font-size:24px;font-weight:750;letter-spacing:-.01em}
.sub{color:var(--muted);margin-top:6px;max-width:820px}
.meta{color:var(--muted);font-size:12.5px;margin-top:8px}
.meta b{color:var(--ink);font-weight:600}
.stats{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end;max-width:520px}
.stat{background:#fff;border:1px solid var(--line);border-radius:12px;padding:8px 12px;
  min-width:76px;box-shadow:var(--shadow)}
.stat .n{font-size:18px;font-weight:750;letter-spacing:-.02em}
.stat .l{font-size:10.5px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted)}
nav.tabs{display:flex;gap:4px;margin-top:20px;flex-wrap:wrap}
.tab-btn{background:transparent;border:0;border-bottom:2px solid transparent;color:var(--muted);
  padding:10px 14px;font-weight:600;border-radius:8px 8px 0 0}
.tab-btn:hover{color:var(--ink);background:#f1f5f9}
.tab-btn.active{color:var(--accent);border-bottom-color:var(--accent);background:#fff}
main{padding:22px 28px 60px;max-width:1680px;margin:0 auto}
.tab{display:none}
.tab.active{display:block}
.controls{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
.controls input[type=text]{flex:1;min-width:220px;max-width:460px;padding:9px 12px;border:1px solid var(--line);
  border-radius:10px;background:#fff;font:inherit;outline:none}
.controls input[type=text]:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(79,70,229,.12)}
.controls select{padding:9px 10px;border:1px solid var(--line);border-radius:10px;background:#fff;font:inherit}
.controls .spacer{flex:1}
.btn{background:#fff;border:1px solid var(--line);border-radius:10px;padding:8px 12px;color:var(--ink);
  font-weight:600;box-shadow:var(--shadow)}
.btn:hover{border-color:#cbd5e1}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.lens-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.lens-label{font-size:11px;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);font-weight:700}
.lens{background:#fff;border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-weight:600;
  color:#334155;box-shadow:var(--shadow)}
.lens:hover{border-color:#cbd5e1}
.lens.active{background:var(--accent);border-color:var(--accent);color:#fff}
.graph-wrap{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:18px;align-items:start}
.canvas-card{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);
  overflow:hidden;position:relative}
#svg{display:block;width:100%;height:min(70vh,820px);background:
  radial-gradient(circle at 1px 1px,#e9edf5 1px,transparent 0) 0 0/22px 22px,#fff;cursor:grab}
#svg:active{cursor:grabbing}
.edge{stroke:#cbd5e1;stroke-width:1.1;opacity:.62}
.edge.claim{stroke:#f0b45a;stroke-dasharray:3 3;opacity:.7}
.edge.hi{stroke:var(--accent);stroke-width:2.2;opacity:1}
.edge.dim{opacity:.08}
.edge.cross{stroke:#94a3b8;opacity:.06}
.section-cell{fill:#f8fafc;stroke:#e2e8f0;stroke-width:1}
.section-label{font-size:12px;font-weight:700;fill:#94a3b8;letter-spacing:.02em}
.edge.hidden{display:none}
.node{cursor:pointer}
.node .shape{stroke:#fff;stroke-width:1.6;filter:drop-shadow(0 1px 1px rgba(15,23,42,.18))}
.node .label{display:none;font-size:9px;fill:#334155;text-anchor:middle;paint-order:stroke;
  stroke:#fff;stroke-width:2.6px;stroke-linejoin:round;pointer-events:none;font-weight:600}
.node.major .label,.node.selected .label,.node:hover .label{display:block}
.node.dim{opacity:.12}
.node.selected .shape{stroke:var(--accent);stroke-width:3}
.node.neighbor .shape{stroke:#0f172a;stroke-width:2}
.node.match .shape{stroke:#0ea5e9;stroke-width:3}
.node.nomatch{opacity:.10}
.node.hidden{display:none}
svg.show-all-labels .node .label{display:block}
.legend{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.lg{display:flex;align-items:center;gap:6px;background:#fff;border:1px solid var(--line);
  border-radius:999px;padding:4px 10px;font-size:11.5px;color:#475569;box-shadow:var(--shadow)}
.dot{width:10px;height:10px;border-radius:50%}
.detail{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);
  padding:18px;position:sticky;top:18px;max-height:calc(72vh + 40px);overflow:auto}
.detail h2{font-size:18px;margin-bottom:4px}
.badge{display:inline-block;font-size:10.5px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;
  padding:3px 8px;border-radius:999px;color:#fff;margin:2px 4px 2px 0}
.badge.soft{background:#eef2ff;color:#4338ca}
.muted{color:var(--muted)}
.small{font-size:12px}
.detail p{margin:10px 0}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 10px}
.chip{border:1px solid var(--line);background:#fff;border-radius:999px;padding:4px 9px;font-size:11.5px;
  color:#334155;box-shadow:var(--shadow)}
.chip:hover{border-color:var(--accent)}
.chip::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;
  background:var(--c,#94a3b8);margin-right:6px;vertical-align:1px}
blockquote{margin:8px 0;padding:9px 12px;border-left:3px solid var(--accent2);background:#f8fafc;
  border-radius:0 8px 8px 0;font-size:12.5px;color:#334155}
blockquote .qmeta{display:block;margin-top:5px;font-size:10.5px;color:var(--muted)}
.rel-list{list-style:none;margin:6px 0;padding:0}
.rel-list li{padding:6px 0;border-bottom:1px dashed var(--line);font-size:12.5px}
.rel-list li:last-child{border-bottom:0}
.rel{font-size:10px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--accent);
  background:#eef2ff;border-radius:6px;padding:2px 6px;margin-right:6px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);
  padding:16px;cursor:pointer;transition:border-color .12s,transform .12s}
.card:hover{border-color:#c7d2fe;transform:translateY(-1px)}
.card h3{font-size:14px;margin:8px 0 6px;font-weight:650}
.card .quote{font-size:12.5px;color:#475569;margin:8px 0 0}
.card .foot{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px;font-size:11px;color:var(--muted)}
.section-title{display:flex;align-items:baseline;gap:10px;margin:4px 0 14px}
.section-title h2{font-size:18px}
.section-title .count{color:var(--muted);font-size:12px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);
  border-radius:12px;overflow:hidden;box-shadow:var(--shadow);font-size:12.5px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#f8fafc;font-size:10.5px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}
tr:last-child td{border-bottom:0}
.panel{background:#fff;border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);
  padding:16px;margin-bottom:16px}
.panel h2{font-size:16px;margin-bottom:10px}
.panel h3{font-size:13px;margin:14px 0 6px;color:#334155}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
.kv .item{background:#f8fafc;border:1px solid var(--line);border-radius:10px;padding:10px}
.kv .item .n{font-size:20px;font-weight:750}
.kv .item .l{font-size:10.5px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:1100px){.graph-wrap{grid-template-columns:1fr}.detail{position:static;max-height:none}
  .two{grid-template-columns:1fr}}
.empty{color:var(--muted);font-style:italic;padding:14px;background:#f8fafc;border-radius:10px}
.tooltip{position:fixed;pointer-events:none;background:#0f172a;color:#fff;padding:7px 10px;border-radius:8px;
  font-size:12px;max-width:360px;opacity:0;transition:opacity .08s;z-index:50;box-shadow:0 8px 24px rgba(0,0,0,.25)}
.tooltip.show{opacity:1}
.tooltip .t{font-weight:700;margin-bottom:2px}
.tooltip .m{color:#cbd5e1;font-size:11px}
details summary{cursor:pointer;font-weight:650;color:#334155;margin:8px 0}
</style>
</head>
<body>
<header>
  <div class="hdr">
    <div>
      <div class="kicker">Freewheel entity graph · sandbox experiment</div>
      <h1 id="title">Loading…</h1>
      <div class="sub" id="subtitle"></div>
      <div class="meta" id="meta"></div>
    </div>
    <div class="stats" id="stats"></div>
  </div>
  <nav class="tabs" id="tabs">
    <button class="tab-btn active" data-tab="graph">Graph</button>
    <button class="tab-btn" data-tab="claims">Claims &amp; Assumptions</button>
    <button class="tab-btn" data-tab="topics">Topics &amp; Lenses</button>
    <button class="tab-btn" data-tab="registry">Registry &amp; Compare</button>
  </nav>
</header>

<main>
  <section id="graph" class="tab active">
    <div class="controls">
      <input id="search" type="text" placeholder="Search entities, claims, evidence… (e.g. building penetration)">
      <select id="typeFilter"></select>
      <select id="sectionFilter"></select>
      <button class="btn" id="labelToggle">Labels: major</button>
      <button class="btn" id="resetView">Reset view</button>
      <span class="spacer"></span>
      <span class="muted small" id="matchCount"></span>
    </div>
    <div class="lens-row" id="lensRow"></div>
    <div class="graph-wrap">
      <div class="canvas-card">
        <svg id="svg" viewBox="0 0 1400 950" preserveAspectRatio="xMidYMid meet">
          <g id="viewport">
            <g id="section-cells"></g>
            <g id="edges"></g>
            <g id="nodes"></g>
          </g>
        </svg>
      </div>
      <aside class="detail" id="detail">
        <p class="muted">Click a node to inspect it. Drag the background to pan; scroll to zoom.</p>
      </aside>
    </div>
    <div class="legend" id="legend"></div>
  </section>

  <section id="claims" class="tab">
    <div class="controls">
      <input id="claimSearch" type="text" placeholder="Filter claims and assumptions…">
      <div id="kindFilters" class="lens-row" style="margin:0"></div>
      <span class="spacer"></span>
      <span class="muted small" id="claimCount"></span>
    </div>
    <div class="grid" id="claimGrid"></div>
  </section>

  <section id="topics" class="tab">
    <div class="controls">
      <input id="lensInput" type="text" placeholder="Try a lens: auction design, economist, interference, building penetration…">
      <button class="btn primary" id="lensApply">Apply lens</button>
      <button class="btn" id="lensClear">Clear</button>
      <span class="spacer"></span>
      <span class="muted small" id="lensCount"></span>
    </div>
    <div class="lens-row" id="lensPresets"></div>
    <div class="grid" id="topicGrid"></div>
  </section>

  <section id="registry" class="tab">
    <div id="registryBody"></div>
  </section>
</main>

<div class="tooltip" id="tooltip"></div>
<script>
const DATA = __DATA_JSON__;
const byId = new Map(DATA.nodes.map(n => [n.id, n]));
const LAYOUT=DATA.layout||{width:1400,height:950};
const state = {selected:null, query:'', lens:null, typeFilter:'all', sectionFilter:'all', showLabels:true,
  view:{x:0,y:0,w:LAYOUT.width,h:LAYOUT.height}};

function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function fmt(n){return (n==null?'0':n).toLocaleString();}
function trunc(s,n){s=String(s||'');return s.length>n?s.slice(0,n-1)+'…':s;}

/* ---------- header ---------- */
function renderHeader(){
  document.getElementById('title').textContent = DATA.meta.title || 'Freewheel entity graph';
  document.getElementById('subtitle').textContent = DATA.meta.summary || '';
  const m = DATA.meta;
  document.getElementById('meta').innerHTML =
    `<b>Filer:</b> ${esc(m.filer||'—')} &nbsp;·&nbsp; <b>Type:</b> ${esc(m.type||'—')}` +
    ` &nbsp;·&nbsp; <b>Date:</b> ${esc((m.date||'').slice(0,10)||'—')}` +
    ` &nbsp;·&nbsp; <b>Docket:</b> ${esc(m.dockets||'—')}` +
    ` &nbsp;·&nbsp; ${fmt(m.words)} words / ${fmt(m.n_chunks)} chunks`;
  const s = DATA.stats;
  const chips = [
    ['entities', s.n_nodes], ['relations', s.n_edges], ['claims', s.n_claims],
    ['assumptions', s.n_assumptions], ['topics', s.n_topics], ['types', s.n_types],
    ['new types', s.n_new_types], ['merged', s.n_merged],
  ];
  document.getElementById('stats').innerHTML = chips.map(([l,n]) =>
    `<div class="stat"><div class="n">${fmt(n)}</div><div class="l">${l}</div></div>`).join('');
}

/* ---------- tabs ---------- */
function switchTab(name){
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.toggle('active', b.dataset.tab===name));
  document.querySelectorAll('.tab').forEach(s=>s.classList.toggle('active', s.id===name));
  window.scrollTo({top:0,behavior:'smooth'});
}
document.getElementById('tabs').addEventListener('click', e=>{
  const b=e.target.closest('.tab-btn'); if(b) switchTab(b.dataset.tab);
});

/* ---------- graph render ---------- */
const svg=document.getElementById('svg'), edgeLayer=document.getElementById('edges'),
  nodeLayer=document.getElementById('nodes'), sectionLayer=document.getElementById('section-cells');
const SVGNS='http://www.w3.org/2000/svg';
function el(tag,attrs={}){const e=document.createElementNS(SVGNS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);return e;}

function shapeFor(n){
  const r=n.r;
  if(n.claimish){
    return el('path',{d:`M0,${-r} L${r},0 L0,${r} L${-r},0 Z`,class:'shape',fill:n.color});
  }
  if(n.type==='Topic'){
    const p=[];for(let i=0;i<6;i++){const a=Math.PI/3*i-Math.PI/6;p.push(`${(r*Math.cos(a)).toFixed(1)},${(r*Math.sin(a)).toFixed(1)}`);}
    return el('polygon',{points:p.join(' '),class:'shape',fill:n.color});
  }
  if(['Technology','SpectrumBand','Standard','Metric','Method','Product','Dataset','Quantity','LegalAuthority','Role','Event'].includes(n.type)){
    return el('rect',{x:-r,y:-r,width:2*r,height:2*r,rx:Math.min(4,r*0.35),class:'shape',fill:n.color});
  }
  return el('circle',{r:r,class:'shape',fill:n.color});
}

function renderSectionCells(){
  if(!DATA.section_cells || !DATA.section_cells.length) return;
  sectionLayer.innerHTML='';
  for(const c of DATA.section_cells){
    sectionLayer.appendChild(el('rect',{x:c.x+4,y:c.y+4,width:c.w-8,height:c.h-8,
      rx:12,class:'section-cell'}));
    const sec=(DATA.sections||[]).find(s=>s.id===c.id);
    const label=el('text',{x:c.x+16,y:c.y+22,class:'section-label'});
    label.textContent=sec?sec.label:(c.id==='__global__'?'Global':'Section');
    sectionLayer.appendChild(label);
  }
}
function renderGraph(){
  edgeLayer.innerHTML=''; nodeLayer.innerHTML='';
  renderSectionCells();
  for(const e of DATA.edges){
    const s=byId.get(e.source), t=byId.get(e.target);
    if(!s||!t) continue;
    const sSec=new Set(s.sections||[]), tSec=new Set(t.sections||[]);
    const cross=(sSec.size||tSec.size) && ![...sSec].some(x=>tSec.has(x));
    const line=el('line',{x1:s.x,y1:s.y,x2:t.x,y2:t.y,
      class:'edge '+e.kind+(cross?' cross':'')});
    line.dataset.source=e.source; line.dataset.target=e.target; line.dataset.relation=e.relation;
    const title=el('title');
    title.textContent = `${e.relation}: ${s.name} → ${t.name}` + (e.evidence&&e.evidence[0]?`\n“${trunc(e.evidence[0].quote,180)}”`:'');
    line.appendChild(title);
    edgeLayer.appendChild(line);
  }
  for(const n of DATA.nodes){
    const major = !n.claimish && (n.degree>=4 || ['Document','Proceeding','Topic'].includes(n.type));
    const g=el('g',{class:'node '+(n.claimish?'claim ':'')+(major?'major':''),transform:`translate(${n.x},${n.y})`});
    g.dataset.id=n.id;
    g.appendChild(shapeFor(n));
    const label=el('text',{x:0,y:n.r+11,class:'label'});
    label.textContent=trunc(n.name,42);
    g.appendChild(label);
    const title=el('title');
    title.textContent=`${n.name}\n${n.type}${n.subtype?' / '+n.subtype:''} · degree ${n.degree}`;
    g.appendChild(title);
    g.addEventListener('click',ev=>{ev.stopPropagation();selectNode(n.id);});
    g.addEventListener('mouseenter',ev=>showTip(ev,n));
    g.addEventListener('mousemove',ev=>moveTip(ev));
    g.addEventListener('mouseleave',hideTip);
    nodeLayer.appendChild(g);
  }
}

/* ---------- selection / detail ---------- */
function neighborsOf(id){
  const s=new Set();
  for(const e of DATA.edges){if(e.source===id)s.add(e.target);if(e.target===id)s.add(e.source);}
  return s;
}
function selectNode(id){
  state.selected=id;
  const nb=neighborsOf(id);
  document.querySelectorAll('.node').forEach(g=>{
    const nid=g.dataset.id;
    g.classList.toggle('selected',nid===id);
    g.classList.toggle('neighbor',nb.has(nid));
    g.classList.toggle('dim',nid!==id && !nb.has(nid));
  });
  document.querySelectorAll('.edge').forEach(l=>{
    const on=l.dataset.source===id||l.dataset.target===id;
    l.classList.toggle('hi',on); l.classList.toggle('dim',!on);
  });
  renderDetail(id);
}
function clearSelection(){
  state.selected=null;
  document.querySelectorAll('.node').forEach(g=>g.classList.remove('selected','neighbor','dim'));
  document.querySelectorAll('.edge').forEach(l=>l.classList.remove('hi','dim'));
  renderDetail(null);
}
function chip(id){
  const n=byId.get(id); if(!n) return '';
  return `<button class="chip" data-goto="${esc(id)}" style="--c:${n.color}">${esc(n.name)}</button>`;
}
function renderDetail(id){
  const d=document.getElementById('detail');
  if(!id){
    const top=DATA.stats.top_degree.slice(0,8).map(x=>
      `<li><button class="chip" data-goto="${esc(x.id)}" style="--c:${(byId.get(x.id)||{}).color||'#94a3b8'}">${esc(x.name)}</button>
       <span class="muted small">${esc(x.type)} · ${x.degree} links</span></li>`).join('');
    d.innerHTML=`<h2>Graph detail</h2><p class="muted">Click a node to inspect it. Drag the background to pan; scroll to zoom.</p>
      <h3 style="font-size:13px;margin-top:16px">Most connected</h3><ul class="rel-list">${top}</ul>`;
    return;
  }
  const n=byId.get(id); if(!n){d.innerHTML='';return;}
  const out=DATA.edges.filter(e=>e.source===id);
  const inc=DATA.edges.filter(e=>e.target===id);
  let html=`<span class="badge" style="background:${n.color}">${esc(n.type||'Other')}</span>`;
  if(n.subtype) html+=`<span class="badge soft">${esc(n.subtype)}</span>`;
  if(n.claimish&&n.claim_kind) html+=`<span class="badge" style="background:var(--claim)">${esc(n.claim_kind)}</span>`;
  html+=`<h2>${esc(n.name)}</h2>`;
  if(n.description) html+=`<p class="muted">${esc(n.description)}</p>`;
  if(n.aliases&&n.aliases.length) html+=`<p class="small"><b>Aliases:</b> ${n.aliases.map(esc).join(', ')}</p>`;
  if(n.member_names&&n.member_names.length>1) html+=`<p class="small muted">Merged mentions: ${n.member_names.map(esc).join(', ')}</p>`;
  if((n.sections||[]).length){
    const labels=n.sections.map(id=>{const s=(DATA.sections||[]).find(x=>x.id===id);return s?s.label:id;});
    html+=`<p class="small muted">Sections: ${labels.map(esc).join(' · ')}</p>`;
  }
  if(n.claimish){
    if((n.about_ids||[]).length) html+=`<div class="small" style="margin-top:10px"><b>About</b></div><div class="chips">${n.about_ids.map(chip).join('')}</div>`;
    if(n.asserted_by_id) html+=`<div class="small"><b>Asserted by</b></div><div class="chips">${chip(n.asserted_by_id)}</div>`;
    if((n.challenges_ids||[]).length) html+=`<div class="small"><b>Challenges</b></div><div class="chips">${n.challenges_ids.map(chip).join('')}</div>`;
    if((n.topic_ids||[]).length) html+=`<div class="small"><b>Topics</b></div><div class="chips">${n.topic_ids.map(chip).join('')}</div>`;
  }
  if((n.evidence||[]).length){
    html+=`<h3 style="font-size:13px;margin-top:14px">Evidence</h3>`;
    html+=n.evidence.slice(0,5).map(ev=>`<blockquote>${esc(ev.quote)}<span class="qmeta">chunk ${esc(ev.chunk_id)} · page ${esc(ev.page)}</span></blockquote>`).join('');
  }
  const relLine=(e,dir)=>{
    const other=dir==='out'?byId.get(e.target):byId.get(e.source);
    if(!other) return '';
    return `<li><span class="rel">${esc(e.relation)}</span>${dir==='out'?'→':'←'} <button class="chip" data-goto="${esc(other.id)}" style="--c:${other.color}">${esc(other.name)}</button></li>`;
  };
  if(out.length||inc.length){
    html+=`<h3 style="font-size:13px;margin-top:14px">Relations <span class="muted small">(${out.length} out / ${inc.length} in)</span></h3><ul class="rel-list">`;
    html+=out.slice(0,40).map(e=>relLine(e,'out')).join('');
    html+=inc.slice(0,40).map(e=>relLine(e,'in')).join('');
    html+=`</ul>`;
  }
  d.innerHTML=html;
}
document.getElementById('detail').addEventListener('click',e=>{
  const b=e.target.closest('[data-goto]'); if(b){selectNode(b.dataset.goto);}
});

/* ---------- tooltip ---------- */
const tip=document.getElementById('tooltip');
function showTip(ev,n){
  tip.innerHTML=`<div class="t">${esc(n.name)}</div><div class="m">${esc(n.type)}${n.subtype?' / '+esc(n.subtype):''} · degree ${n.degree}</div>`;
  tip.classList.add('show'); moveTip(ev);
}
function moveTip(ev){tip.style.left=(ev.clientX+14)+'px';tip.style.top=(ev.clientY+14)+'px';}
function hideTip(){tip.classList.remove('show');}

/* ---------- pan / zoom ---------- */
function applyView(){svg.setAttribute('viewBox',`${state.view.x} ${state.view.y} ${state.view.w} ${state.view.h}`);}
let pan=null;
svg.addEventListener('mousedown',e=>{
  if(e.target.closest('.node')) return;
  pan={x:e.clientX,y:e.clientY,vb:{...state.view}};
});
window.addEventListener('mousemove',e=>{
  if(!pan) return;
  const dx=(e.clientX-pan.x)/svg.clientWidth*state.view.w;
  const dy=(e.clientY-pan.y)/svg.clientHeight*state.view.h;
  state.view.x=pan.vb.x-dx; state.view.y=pan.vb.y-dy; applyView();
});
window.addEventListener('mouseup',()=>{pan=null;});
svg.addEventListener('wheel',e=>{
  e.preventDefault();
  const rect=svg.getBoundingClientRect();
  const mx=(e.clientX-rect.left)/rect.width, my=(e.clientY-rect.top)/rect.height;
  const f=e.deltaY>0?1.12:0.89;
  const vw=state.view.w*f, vh=state.view.h*f;
  const wx=state.view.x+mx*state.view.w, wy=state.view.y+my*state.view.h;
  state.view={x:wx-mx*vw,y:wy-my*vh,w:vw,h:vh}; applyView();
},{passive:false});
svg.addEventListener('click',e=>{if(!e.target.closest('.node')) clearSelection();});
document.getElementById('resetView').addEventListener('click',()=>{
  state.sectionFilter='all';
  const sf=document.getElementById('sectionFilter'); if(sf) sf.value='all';
  state.view={x:0,y:0,w:LAYOUT.width,h:LAYOUT.height}; applyView();
  clearSelection(); applyFilter();
});
document.getElementById('labelToggle').addEventListener('click',e=>{
  state.showAllLabels=!state.showAllLabels;
  svg.classList.toggle('show-all-labels',state.showAllLabels);
  e.target.textContent='Labels: '+(state.showAllLabels?'all':'major');
});

/* ---------- filters / lenses ---------- */
function lensTerms(){
  if(!state.lens) return [];
  const l=DATA.lenses.find(x=>x.id===state.lens);
  return l?l.terms.map(t=>t.toLowerCase()):[];
}
function applyFilter(){
  const q=state.query.trim().toLowerCase();
  const terms=(q?q.split(/\s+/):[]).concat(lensTerms());
  let matches=0;
  const visible=new Set();
  document.querySelectorAll('.node').forEach(g=>{
    const n=byId.get(g.dataset.id);
    const typeOk=state.typeFilter==='all'||n.type===state.typeFilter;
    const secOk=state.sectionFilter==='all'||(n.sections||[]).includes(state.sectionFilter);
    const hay=[n.name,n.type,n.subtype,n.description,(n.aliases||[]).join(' '),
      (n.evidence||[]).map(e=>e.quote).join(' '),
      (n.about_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' '),
      (n.topic_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' ')].join(' ').toLowerCase();
    const textOk=terms.length===0||terms.some(t=>hay.includes(t));
    const ok=typeOk&&secOk&&textOk;
    g.classList.toggle('hidden',!(typeOk&&secOk));
    g.classList.toggle('match',ok&&terms.length>0);
    g.classList.toggle('nomatch',typeOk&&secOk&&!textOk);
    if(ok) {matches++; visible.add(n.id);}
  });
  document.querySelectorAll('.edge').forEach(l=>{
    const ok=visible.has(l.dataset.source)&&visible.has(l.dataset.target);
    l.classList.toggle('hidden',!ok);
  });
  document.getElementById('matchCount').textContent=
    terms.length?`${matches} matching nodes`:'';
}
document.getElementById('search').addEventListener('input',e=>{
  state.query=e.target.value; state.lens=null;
  document.querySelectorAll('.lens').forEach(x=>x.classList.remove('active'));
  applyFilter();
});
function renderTypeFilter(){
  const sel=document.getElementById('typeFilter');
  const types=Object.keys(DATA.stats.by_type);
  sel.innerHTML=`<option value="all">All types (${types.length})</option>`+
    types.map(t=>`<option value="${esc(t)}">${esc(t)} (${DATA.stats.by_type[t]})</option>`).join('');
  sel.addEventListener('change',e=>{state.typeFilter=e.target.value;applyFilter();});
}
function zoomToSection(id){
  if(!DATA.section_cells || !DATA.section_cells.length) return;
  if(id==='all'){state.view={x:0,y:0,w:LAYOUT.width,h:LAYOUT.height};applyView();return;}
  const c=DATA.section_cells.find(x=>x.id===id);
  if(c){const pad=18;state.view={x:c.x-pad,y:c.y-pad,w:c.w+2*pad,h:c.h+2*pad};applyView();}
}
function renderSectionFilter(){
  const sel=document.getElementById('sectionFilter');
  const secs=DATA.sections||[];
  if(!secs.length){sel.style.display='none';return;}
  sel.innerHTML=`<option value="all">All sections (${secs.length})</option>`+
    secs.map(s=>`<option value="${esc(s.id)}">${esc(s.label)} (${s.count})</option>`).join('');
  sel.addEventListener('change',e=>{
    state.sectionFilter=e.target.value; applyFilter();
    zoomToSection(e.target.value);
  });
}
function renderLenses(){
  const row=document.getElementById('lensRow');
  const rowLenses=DATA.lenses.slice(0,14);
  row.innerHTML=`<span class="lens-label">Lenses</span>`+rowLenses.map(l=>
    `<button class="lens" data-lens="${esc(l.id)}">${esc(l.label)}</button>`).join('');
  row.addEventListener('click',e=>{
    const b=e.target.closest('.lens'); if(!b) return;
    const id=b.dataset.lens;
    state.lens=(state.lens===id)?null:id;
    state.query=''; document.getElementById('search').value='';
    row.querySelectorAll('.lens').forEach(x=>x.classList.toggle('active',x.dataset.lens===state.lens));
    if(state.lens) switchTab('graph');
    applyFilter();
  });
  const presets=document.getElementById('lensPresets');
  presets.innerHTML=`<span class="lens-label">All lenses</span>`+DATA.lenses.map(l=>
    `<button class="lens" data-lens="${esc(l.id)}">${esc(l.label)}</button>`).join('');
  presets.addEventListener('click',e=>{
    const b=e.target.closest('.lens'); if(!b) return;
    state.lens=b.dataset.lens; state.query='';
    switchTab('graph');
    document.querySelectorAll('#lensRow .lens').forEach(x=>x.classList.toggle('active',x.dataset.lens===state.lens));
    applyFilter();
  });
}

/* ---------- legend ---------- */
function renderLegend(){
  const order=Object.keys(DATA.stats.by_type);
  document.getElementById('legend').innerHTML=order.map(t=>
    `<span class="lg"><span class="dot" style="background:${DATA.type_colors[t]||'#94a3b8'}"></span>${esc(t)} · ${DATA.stats.by_type[t]}</span>`).join('');
}

/* ---------- claims tab ---------- */
function claimNodes(){
  return DATA.nodes.filter(n=>n.claimish);
}
function renderClaims(){
  const q=(document.getElementById('claimSearch').value||'').toLowerCase();
  const kind=state.claimKind||'all';
  const claims=claimNodes().filter(n=>{
    const kindOk=kind==='all'||(n.claim_kind||n.type)===kind;
    const hay=[n.name,n.description,(n.about_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' '),
      (n.topic_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' '),
      (n.evidence||[]).map(e=>e.quote).join(' ')].join(' ').toLowerCase();
    return kindOk&&(!q||q.split(/\s+/).some(t=>hay.includes(t)));
  });
  document.getElementById('claimCount').textContent=`${claims.length} claims / assumptions`;
  const grid=document.getElementById('claimGrid');
  if(!claims.length){grid.innerHTML='<div class="empty">No claims match this filter.</div>';return;}
  grid.innerHTML=claims.map(n=>{
    const about=(n.about_ids||[]).map(x=>(byId.get(x)||{}).name).filter(Boolean).slice(0,4);
    const topics=(n.topic_ids||[]).map(x=>(byId.get(x)||{}).name).filter(Boolean).slice(0,3);
    const ev=(n.evidence||[])[0];
    return `<div class="card" data-goto="${esc(n.id)}">
      <span class="badge" style="background:${n.color}">${esc(n.type)}</span>
      ${n.claim_kind?`<span class="badge soft">${esc(n.claim_kind)}</span>`:''}
      <h3>${esc(n.name)}</h3>
      ${about.length?`<div class="chips">${about.map(a=>`<span class="chip" style="--c:${n.color}">${esc(a)}</span>`).join('')}</div>`:''}
      ${topics.length?`<div class="small muted">Topics: ${topics.map(esc).join(', ')}</div>`:''}
      ${ev?`<div class="quote">“${esc(trunc(ev.quote,220))}”</div>`:''}
      <div class="foot"><span>${n.asserted_by_id?('Asserted by '+esc((byId.get(n.asserted_by_id)||{}).name||'')):'No asserted-by'}</span>
        <span>${(n.evidence||[]).length} evidence</span><span>degree ${n.degree}</span></div>
    </div>`;
  }).join('');
  grid.querySelectorAll('[data-goto]').forEach(c=>c.addEventListener('click',()=>{
    selectNode(c.dataset.goto); switchTab('graph');
  }));
}
function renderKindFilters(){
  const kinds=[...new Set(claimNodes().map(n=>n.claim_kind||n.type))].sort();
  const box=document.getElementById('kindFilters');
  box.innerHTML=`<span class="lens-label">Kind</span><button class="lens active" data-kind="all">All</button>`+
    kinds.map(k=>`<button class="lens" data-kind="${esc(k)}">${esc(k)}</button>`).join('');
  box.addEventListener('click',e=>{
    const b=e.target.closest('.lens'); if(!b) return;
    state.claimKind=b.dataset.kind;
    box.querySelectorAll('.lens').forEach(x=>x.classList.toggle('active',x.dataset.kind===state.claimKind));
    renderClaims();
  });
}
document.getElementById('claimSearch').addEventListener('input',renderClaims);

/* ---------- topics tab ---------- */
function claimNodes(){return DATA.nodes.filter(n=>n.claimish);}
function nodeHay(n){
  return [n.name,n.type,n.subtype,n.description,(n.aliases||[]).join(' '),
    (n.about_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' '),
    (n.topic_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' '),
    (n.evidence||[]).map(e=>e.quote).join(' ')].join(' ').toLowerCase();
}
function claimHay(n){
  return [n.name,n.description,(n.about_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' '),
    (n.topic_ids||[]).map(x=>(byId.get(x)||{}).name||'').join(' '),
    (n.evidence||[]).map(e=>e.quote).join(' ')].join(' ').toLowerCase();
}
function claimCountForTopic(tid){
  const t=byId.get(tid); if(!t) return 0;
  const keys=[t.name,...(t.aliases||[])].map(s=>s.toLowerCase());
  return claimNodes().filter(c=>{const h=claimHay(c);return keys.some(k=>h.includes(k));}).length;
}
function lensMatches(lens){
  const terms=lens.terms.map(t=>t.toLowerCase());
  const claims=claimNodes().filter(n=>{const h=claimHay(n);return terms.some(t=>h.includes(t));});
  const entities=DATA.nodes.filter(n=>{const h=nodeHay(n);return terms.some(t=>h.includes(t));});
  return {claims,entities};
}
function renderTopics(){
  const grid=document.getElementById('topicGrid');
  const lenses=DATA.lenses.map(l=>({l,...lensMatches(l)}));
  const topics=DATA.nodes.filter(n=>n.type==='Topic')
    .map(n=>({n,c:claimCountForTopic(n.id)}))
    .sort((a,b)=>b.c-a.c||b.n.degree-a.n.degree);
  let html='<div class="section-title" style="grid-column:1/-1"><h2>Lenses</h2>'
    +'<span class="count">click a lens to filter the graph</span></div>';
  html+=lenses.map(x=>`<div class="card" data-lens="${esc(x.l.id)}">
    <span class="badge" style="background:var(--accent)">Lens</span>
    <h3>${esc(x.l.label)}</h3>
    <div class="foot"><span>${x.claims.length} claims</span><span>${x.entities.length} entities</span></div>
    ${x.claims.length?`<div class="quote">${x.claims.slice(0,3).map(c=>'• '+esc(trunc(c.name,110))).join('<br>')}</div>`:'<div class="quote muted">No matches in this filing.</div>'}
  </div>`).join('');
  html+='<div class="section-title" style="grid-column:1/-1;margin-top:18px"><h2>Extracted topics</h2>'
    +`<span class="count">${topics.length} topic nodes</span></div>`;
  html+=topics.length?topics.map(x=>{
    const claims=claimNodes().filter(c=>{const h=claimHay(c);return [x.n.name,...(x.n.aliases||[])].map(s=>s.toLowerCase()).some(k=>h.includes(k));}).slice(0,3);
    return `<div class="card" data-goto="${esc(x.n.id)}">
      <span class="badge" style="background:${x.n.color}">Topic</span>
      <h3>${esc(x.n.name)}</h3>
      <div class="foot"><span>${x.c} claims</span><span>degree ${x.n.degree}</span></div>
      ${claims.length?`<div class="quote">${claims.map(c=>'• '+esc(trunc(c.name,110))).join('<br>')}</div>`:''}
    </div>`;
  }).join(''):'<div class="empty" style="grid-column:1/-1">No Topic nodes were extracted.</div>';
  grid.innerHTML=html;
  grid.querySelectorAll('[data-lens]').forEach(c=>c.addEventListener('click',()=>{
    state.lens=c.dataset.lens; state.query='';
    switchTab('graph');
    document.querySelectorAll('#lensRow .lens').forEach(x=>x.classList.toggle('active',x.dataset.lens===state.lens));
    applyFilter();
  }));
  grid.querySelectorAll('[data-goto]').forEach(c=>c.addEventListener('click',()=>{
    selectNode(c.dataset.goto); switchTab('graph');
  }));
}
document.getElementById('lensApply').addEventListener('click',()=>{
  state.query=document.getElementById('lensInput').value;
  state.lens=null;
  switchTab('graph');
  document.getElementById('search').value=state.query;
  applyFilter();
});
document.getElementById('lensClear').addEventListener('click',()=>{
  document.getElementById('lensInput').value='';
  state.query=''; state.lens=null;
  document.getElementById('search').value='';
  document.querySelectorAll('.lens').forEach(x=>x.classList.remove('active'));
  switchTab('graph'); applyFilter();
});

/* ---------- registry tab ---------- */
function table(headers,rows){
  return `<table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}
function renderRegistry(){
  const s=DATA.stats, r=DATA.registry, c=DATA.compare;
  const cmpRows=[
    ['Positions', c.current.positions, c.freewheel.entities],
    ['Arguments / relations', c.current.arguments, c.freewheel.relations],
    ['Claims / assumptions', '—', c.freewheel.claims],
    ['Assumptions', '—', c.freewheel.assumptions],
    ['Recommendations', '—', c.freewheel.recommendations],
    ['Topics', '—', c.freewheel.topics],
    ['Organizations', '—', c.freewheel.organizations],
    ['People', '—', c.freewheel.people],
    ['Technologies', '—', c.freewheel.technologies],
    ['Spectrum bands', '—', c.freewheel.bands],
    ['Standards', '—', c.freewheel.standards],
    ['Metrics', '—', c.freewheel.metrics],
    ['Documents', '—', c.freewheel.documents],
    ['Proceedings', '—', c.freewheel.proceedings],
    ['Methods', '—', c.freewheel.methods],
    ['Quantities', '—', c.freewheel.quantities],
  ];
  const typeRows=Object.entries(s.by_type).map(([t,n])=>[
    `<b>${esc(t)}</b>`, n, esc((DATA.nodes.filter(x=>x.type===t)[0]||{}).name||'')]);
  const relRows=Object.entries(s.by_relation).map(([t,n])=>[`<b>${esc(t)}</b>`,n]);
  const tmRows=Object.entries(r.type_map||{}).map(([raw,v])=>{
    const o=typeof v==='object'?v:{canonical:v};
    return [esc(raw), esc(o.canonical||''), o.new?'<b style="color:#b45309">new</b>':'', esc(o.reason||'')];
  });
  const rmRows=Object.entries(r.relation_map||{}).map(([raw,v])=>{
    const o=typeof v==='object'?v:{canonical:v};
    return [esc(raw), esc(o.canonical||''), o.new?'<b style="color:#b45309">new</b>':'', esc(o.reason||'')];
  });
  const mergeRows=DATA.nodes.filter(n=>(n.member_names||[]).length>1)
    .map(n=>[`<b>${esc(n.name)}</b>`, esc(n.member_names.join(' · '))]);
  const newTypeRows=(r.new_types||[]).map(t=>[
    esc(t.name||t), esc(t.description||''), esc((t.examples||[]).join(', '))]);
  const newRelRows=(r.new_relations||[]).map(t=>[
    esc(t.name||t), esc(t.description||''), esc(t.example||'')]);
  const noteRows=(r.notes||[]).map(n=>[esc(n)]);
  const assumptionRows=DATA.nodes.filter(n=>n.type==='Assumption'||(n.claim_kind||'').startsWith('assum'))
    .slice(0,20).map(n=>[`<b>${esc(n.name)}</b>`, esc((n.about_ids||[]).map(x=>(byId.get(x)||{}).name).filter(Boolean).join(', ')), esc(n.asserted_by_id?((byId.get(n.asserted_by_id)||{}).name||''):'')]);
  document.getElementById('registryBody').innerHTML=`
    <div class="panel"><h2>Pipeline comparison</h2>
      <p class="muted small">The issue/position census (left) vs this freewheel entity graph (right). The freewheel layer adds assumptions, topics, authors, studies, standards, and metrics that the issue spine does not model.</p>
      ${table(['Layer', 'Issue/position pipeline', 'Freewheel graph'], cmpRows)}
    </div>
    <div class="two">
      <div class="panel"><h2>Entity type registry</h2>
        ${table(['Type','Count','Example'], typeRows)}
      </div>
      <div class="panel"><h2>Relation registry</h2>
        ${table(['Relation','Count'], relRows)}
      </div>
    </div>
    <div class="panel"><h2>Labeling agent: type normalization</h2>
      ${tmRows.length?table(['Raw type','Canonical','New','Reason'], tmRows):'<div class="empty">No type remaps reported.</div>'}
      <h3>Alias merges</h3>
      ${mergeRows.length?table(['Canonical','Merged mentions'], mergeRows):'<div class="empty">No multi-mention merges.</div>'}
    </div>
    <div class="panel"><h2>Labeling agent: relation normalization</h2>
      ${rmRows.length?table(['Raw relation','Canonical','New','Reason'], rmRows):'<div class="empty">No relation remaps reported.</div>'}
    </div>
    <div class="two">
      <div class="panel"><h2>Proposed new types</h2>
        ${newTypeRows.length?table(['Type','Description','Examples'], newTypeRows):'<div class="empty">None proposed.</div>'}
      </div>
      <div class="panel"><h2>Proposed new relations</h2>
        ${newRelRows.length?table(['Relation','Description','Example'], newRelRows):'<div class="empty">None proposed.</div>'}
      </div>
    </div>
    <div class="panel"><h2>Assumptions extracted</h2>
      ${assumptionRows.length?table(['Assumption','About','Asserted by'], assumptionRows):'<div class="empty">No assumption nodes.</div>'}
    </div>
    <div class="panel"><h2>Normalization notes</h2>
      ${noteRows.length?`<ul class="rel-list">${noteRows.map(n=>`<li>${n[0]}</li>`).join('')}</ul>`:'<div class="empty">No notes.</div>'}
    </div>
    <div class="panel"><h2>Seed dictionary</h2>
      <details><summary>${(r.seed_types||[]).length} entity types · ${(r.seed_relations||[]).length} relation types</summary>
        <p class="small"><b>Entity types:</b> ${(r.seed_types||[]).map(esc).join(', ')}</p>
        <p class="small"><b>Relation types:</b> ${(r.seed_relations||[]).map(esc).join(', ')}</p>
      </details>
    </div>`;
}

/* ---------- boot ---------- */
renderHeader(); renderTypeFilter(); renderSectionFilter(); renderLenses(); renderGraph(); renderLegend();
renderDetail(null); renderClaims(); renderKindFilters(); renderTopics(); renderRegistry();
applyView();

/* deep links: ?tab=graph|claims|topics|registry&lens=interference */
const params=new URLSearchParams(location.search);
const initialTab=params.get('tab');
if(initialTab && document.getElementById(initialTab)) switchTab(initialTab);
const initialLens=params.get('lens');
if(initialLens){
  state.lens=initialLens; switchTab('graph');
  document.querySelectorAll('#lensRow .lens').forEach(x=>x.classList.toggle('active',x.dataset.lens===initialLens));
  applyFilter();
}
const initialSelect=params.get('select');
if(initialSelect && byId.get(initialSelect)){switchTab('graph');selectNode(initialSelect);}
const initialSection=params.get('section');
if(initialSection){
  state.sectionFilter=initialSection;
  const sf=document.getElementById('sectionFilter'); if(sf) sf.value=initialSection;
  switchTab('graph'); applyFilter(); zoomToSection(initialSection);
}
</script>
</body>
</html>
"""


def render_html(graph: dict, out_path: str | Path) -> Path:
    data_json = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.replace("__DATA_JSON__", data_json)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html)
    return path
