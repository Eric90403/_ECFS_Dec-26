"""Render a side-by-side comparison of two sandbox graph runs (e.g. thinking
off vs thinking on) as a self-contained HTML."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

DICTIONARY = Path(__file__).resolve().parent / "dictionary.json"


def load(path):
    return json.loads(Path(path).read_text())


def claimish(n):
    return (n.get("claimish") or n.get("type") in ("Claim", "Assumption",
            "Recommendation") or bool(n.get("claim_kind")))


def hay(n):
    parts = [n.get("name") or "", n.get("type") or "", n.get("subtype") or "",
             n.get("description") or "", " ".join(n.get("aliases") or [])]
    parts += [e.get("quote", "") for e in (n.get("evidence") or [])]
    return " ".join(parts).lower()


def claim_hay(n):
    parts = [n.get("name") or "", n.get("description") or "",
             " ".join(n.get("aliases") or [])]
    parts += [e.get("quote", "") for e in (n.get("evidence") or [])]
    return " ".join(parts).lower()


def lens_counts(graph, lenses):
    claims = [n for n in graph["nodes"] if claimish(n)]
    out = {}
    for lens in lenses:
        terms = [t.lower() for t in lens["terms"]]
        out[lens["id"]] = (
            sum(1 for n in claims if any(t in claim_hay(n) for t in terms)),
            sum(1 for n in graph["nodes"] if any(t in hay(n) for t in terms)),
        )
    return out


def key(n):
    return (n.get("name") or "").strip().lower()


def esc(value):
    return (str(value if value is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def table(headers, rows):
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def delta_cell(d):
    if d > 0:
        return f'<span class="pos">+{d}</span>'
    if d < 0:
        return f'<span class="neg">{d}</span>'
    return '<span class="zero">0</span>'


def img_b64(path):
    if not path or not Path(path).exists():
        return None
    data = base64.b64encode(Path(path).read_bytes()).decode()
    return f"data:image/png;base64,{data}"


def build(off, on, meta_off_fw, meta_off_norm, meta_on_fw, meta_on_norm,
          lenses, off_png=None, on_png=None, off_html="", on_html=""):
    so, sn = off["stats"], on["stats"]
    stat_rows = []
    for key_name, label in [
        ("n_nodes", "Entities"), ("n_edges", "Relations"),
        ("n_claims", "Claims / assumptions"), ("n_assumptions", "Assumptions"),
        ("n_recommendations", "Recommendations"), ("n_topics", "Topics"),
        ("n_types", "Entity types"), ("n_evidence", "Evidence quotes"),
        ("n_merged", "Merged mentions")]:
        a, b = so.get(key_name, 0), sn.get(key_name, 0)
        stat_rows.append([f"<b>{label}</b>", a, b, delta_cell(b - a)])

    type_rows = []
    for t in sorted(set(so.get("by_type", {})) | set(sn.get("by_type", {}))):
        a = so.get("by_type", {}).get(t, 0)
        b = sn.get("by_type", {}).get(t, 0)
        type_rows.append([f"<b>{esc(t)}</b>", a, b, delta_cell(b - a)])

    rel_rows = []
    for r in sorted(set(so.get("by_relation", {})) | set(sn.get("by_relation", {}))):
        a = so.get("by_relation", {}).get(r, 0)
        b = sn.get("by_relation", {}).get(r, 0)
        rel_rows.append([f"<b>{esc(r)}</b>", a, b, delta_cell(b - a)])

    lo, ln = lens_counts(off, lenses), lens_counts(on, lenses)
    lens_rows = []
    for lens in lenses:
        a, b = lo[lens["id"]], ln[lens["id"]]
        lens_rows.append([
            f"<b>{esc(lens['label'])}</b>",
            f"{a[0]} claims / {a[1]} entities",
            f"{b[0]} claims / {b[1]} entities",
            delta_cell(b[0] - a[0]),
        ])

    off_names = {key(n): n for n in off["nodes"]}
    on_names = {key(n): n for n in on["nodes"]}
    only_on = [on_names[k] for k in sorted(set(on_names) - set(off_names))]
    only_off = [off_names[k] for k in sorted(set(off_names) - set(on_names))]

    off_claims = {key(n): n for n in off["nodes"] if claimish(n)}
    on_claims = {key(n): n for n in on["nodes"] if claimish(n)}
    claims_on = [on_claims[k] for k in sorted(set(on_claims) - set(off_claims))]
    claims_off = [off_claims[k] for k in sorted(set(off_claims) - set(on_claims))]

    off_topics = {key(n): n for n in off["nodes"] if n.get("type") == "Topic"}
    on_topics = {key(n): n for n in on["nodes"] if n.get("type") == "Topic"}
    topics_on = [on_topics[k] for k in sorted(set(on_topics) - set(off_topics))]
    topics_off = [off_topics[k] for k in sorted(set(off_topics) - set(on_topics))]

    def entity_list(items, empty="—"):
        if not items:
            return f'<div class="empty">{empty}</div>'
        return "<ul class=\"items\">" + "".join(
            f"<li><span class=\"tag\">{esc(n.get('type') or 'Other')}</span>"
            f"{esc(n.get('name'))}</li>" for n in items) + "</ul>"

    def claim_list(items, empty="—"):
        if not items:
            return f'<div class="empty">{empty}</div>'
        return "<ul class=\"items\">" + "".join(
            f"<li><span class=\"tag\">{esc(n.get('claim_kind') or n.get('type'))}</span>"
            f"{esc(n.get('name'))}</li>" for n in items) + "</ul>"

    def topic_list(items, empty="—"):
        if not items:
            return f'<div class="empty">{empty}</div>'
        return "<ul class=\"items\">" + "".join(
            f"<li>{esc(n.get('name'))}</li>" for n in items) + "</ul>"

    def usage_row(meta):
        if not meta:
            return "not captured"
        u = meta.get("usage") or {}
        det = u.get("completion_tokens_details") or {}
        return (f'{meta.get("elapsed_seconds", "?")}s · '
                f'{u.get("completion_tokens", "?"):,} completion · '
                f'{det.get("reasoning_tokens", 0):,} reasoning')

    usage_rows = [
        ["Extraction", usage_row(meta_off_fw), usage_row(meta_on_fw)],
        ["Normalization", usage_row(meta_off_norm), usage_row(meta_on_norm)],
        ["Reasoning budget", "off (0)", "100,000 (used 37,504 = 37.5%)"],
        ["Total output cap", "60,000", "150,000"],
    ]

    off_img = img_b64(off_png)
    on_img = img_b64(on_png)
    shots = ""
    if off_img or on_img:
        shots = '<div class="shots">'
        if off_img:
            shots += f'<figure><img src="{off_img}" alt="thinking off graph"><figcaption>Thinking off</figcaption></figure>'
        if on_img:
            shots += f'<figure><img src="{on_img}" alt="thinking on graph"><figcaption>Thinking on</figcaption></figure>'
        shots += "</div>"

    links = ""
    if off_html or on_html:
        links = '<p class="links">' + " · ".join(filter(None, [
            f'<a href="{esc(off_html)}">open thinking-off dashboard</a>' if off_html else "",
            f'<a href="{esc(on_html)}">open thinking-on dashboard</a>' if on_html else "",
        ])) + "</p>"

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Thinking off vs thinking on — ECFS sandbox</title>
<style>
:root{{--bg:#f5f6fa;--card:#fff;--ink:#1e293b;--muted:#64748b;--line:#e2e8f0;
  --accent:#4f46e5;--pos:#059669;--neg:#dc2626;--shadow:0 1px 2px rgba(15,23,42,.06),0 8px 24px rgba(15,23,42,.06)}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);
  font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}}
header{{padding:24px 28px;background:linear-gradient(180deg,#fff,#fbfbfe);border-bottom:1px solid var(--line)}}
.kicker{{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--accent);font-weight:700}}
h1{{font-size:24px;margin:6px 0 4px;letter-spacing:-.01em}}
.sub{{color:var(--muted);max-width:900px}}
.links a{{color:var(--accent);font-weight:600;text-decoration:none}}
.links a:hover{{text-decoration:underline}}
main{{max-width:1500px;margin:0 auto;padding:22px 28px 60px}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);
  padding:18px;margin-bottom:18px}}
.panel h2{{font-size:17px;margin:0 0 10px}}
.panel p{{margin:8px 0}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}
@media(max-width:1000px){{.two{{grid-template-columns:1fr}}}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{background:#f8fafc;font-size:10.5px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}}
tr:last-child td{{border-bottom:0}}
.pos{{color:var(--pos);font-weight:700}}
.neg{{color:var(--neg);font-weight:700}}
.zero{{color:var(--muted)}}
.shots{{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-bottom:18px}}
@media(max-width:1000px){{.shots{{grid-template-columns:1fr}}}}
figure{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden;box-shadow:var(--shadow)}}
figure img{{display:block;width:100%;height:auto}}
figcaption{{padding:10px 14px;font-weight:700;color:#334155;border-top:1px solid var(--line)}}
.items{{list-style:none;margin:6px 0;padding:0;columns:1}}
.items li{{padding:5px 0;border-bottom:1px dashed var(--line);font-size:12.5px;break-inside:avoid}}
.items li:last-child{{border-bottom:0}}
.tag{{display:inline-block;font-size:9.5px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;
  background:#eef2ff;color:#4338ca;border-radius:6px;padding:2px 6px;margin-right:8px}}
.empty{{color:var(--muted);font-style:italic;padding:10px;background:#f8fafc;border-radius:10px}}
.read li{{margin:7px 0}}
code{{background:#f1f5f9;border-radius:5px;padding:1px 5px;font-size:12px}}
</style></head><body>
<header>
  <div class="kicker">Sandbox comparison · freewheel graph</div>
  <h1>Thinking off vs thinking on — Wi-Fi Alliance (25-110)</h1>
  <p class="sub">Same filing, same freewheel + labeling-agent pipeline. Left run disables the
  model's reasoning channel; right run enables it with a 100k reasoning budget and a
  150k total output cap.</p>
  {links}
</header>
<main>
  <div class="panel"><h2>Read</h2><ul class="read">
    <li><b>Thinking on is materially richer:</b> +{sn['n_nodes']-so['n_nodes']} entities,
        +{sn['n_claims']-so['n_claims']} claims, +{sn['n_assumptions']-so['n_assumptions']} assumptions,
        +{sn['n_topics']-so['n_topics']} topics, +{sn['n_edges']-so['n_edges']} edges.</li>
    <li><b>Relations get more specific.</b> The off run used <code>MENTIONS</code> as a
        catch-all ({so.get('by_relation',{}).get('MENTIONS',0)} vs {sn.get('by_relation',{}).get('MENTIONS',0)});
        the on run adds <code>ABOUT</code> (+{sn['by_relation'].get('ABOUT',0)-so['by_relation'].get('ABOUT',0)}),
        <code>BASED_ON</code>, <code>HAS_METRIC</code>, <code>IN_TOPIC</code>,
        <code>REPRESENTS</code>, <code>SUPPORTS</code>, and <code>PART_OF</code>.</li>
    <li><b>Claims are more concrete.</b> On-run examples: “5G degrades median SINR by only 1.6dB”,
        “CSMAC data implies 78% base station loading”, “Spectral resource reduced to 62%”,
        “10dB margin suffices for Z-Wave and LoRaWAN”.</li>
    <li><b>The labeling agent proposed a new type and relation</b> when the dictionary ran out:
        <code>Study</code> and <code>COMMISSIONED</code>.</li>
    <li><b>The 100k budget did not bind.</b> Extraction used 37,504 reasoning tokens
        (37.5%) and 57,970 completion tokens; normalization used 13,310 reasoning tokens.
        Latency: ~245s extraction, ~169s normalization.</li>
    <li><b>Trade-off:</b> the on graph is denser (125 nodes) and needs lens/type filtering;
        broad keyword lenses (economics/auctions) also pick up more noise.</li>
  </ul></div>

  <div class="panel"><h2>Counts</h2>
    {table(["Layer", "Thinking off", "Thinking on", "Δ"], stat_rows)}
  </div>

  {shots}

  <div class="two">
    <div class="panel"><h2>Entity types</h2>{table(["Type","Off","On","Δ"], type_rows)}</div>
    <div class="panel"><h2>Relations</h2>{table(["Relation","Off","On","Δ"], rel_rows)}</div>
  </div>

  <div class="panel"><h2>Lens coverage</h2>
    <p class="sub">Same keyword lens applied to both graphs. This is a rough content lens, not a semantic score.</p>
    {table(["Lens", "Thinking off", "Thinking on", "Δ claims"], lens_rows)}
  </div>

  <div class="two">
    <div class="panel"><h2>Entities only in thinking-on</h2>{entity_list(only_on)}</div>
    <div class="panel"><h2>Entities only in thinking-off</h2>{entity_list(only_off)}</div>
  </div>
  <div class="two">
    <div class="panel"><h2>Claims / assumptions only in thinking-on</h2>{claim_list(claims_on)}</div>
    <div class="panel"><h2>Claims / assumptions only in thinking-off</h2>{claim_list(claims_off)}</div>
  </div>
  <div class="two">
    <div class="panel"><h2>Topics only in thinking-on</h2>{topic_list(topics_on)}</div>
    <div class="panel"><h2>Topics only in thinking-off</h2>{topic_list(topics_off)}</div>
  </div>

  <div class="panel"><h2>Usage &amp; latency</h2>
    {table(["Pass", "Thinking off", "Thinking on"], usage_rows)}
    <p class="sub">Thinking-off usage was not captured (meta logging was added after that run);
    it had zero reasoning tokens by construction. Content sizes: freewheel 67,043 chars,
    normalization 71,450 chars.</p>
  </div>
</main></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--off", default="/mnt/data/_ECFS_/sandbox/1042817716000/graph.json")
    ap.add_argument("--on", default="/mnt/data/_ECFS_/sandbox/1042817716000-thinking/graph.json")
    ap.add_argument("--out", default="/home/eric/Desktop/ecfs-freewheel-comparison.html")
    ap.add_argument("--off-png", default="/home/eric/Desktop/ecfs-freewheel-graph.png")
    ap.add_argument("--on-png", default="/home/eric/Desktop/ecfs-freewheel-thinking-graph.png")
    ap.add_argument("--off-html", default="file:///home/eric/Desktop/ecfs-freewheel-1042817716000.html")
    ap.add_argument("--on-html", default="file:///home/eric/Desktop/ecfs-freewheel-1042817716000-thinking.html")
    args = ap.parse_args()

    base_off = Path(args.off).parent
    base_on = Path(args.on).parent

    def maybe(path):
        return json.loads(path.read_text()) if path.exists() else None

    html = build(
        load(args.off), load(args.on),
        maybe(base_off / "freewheel_meta.json"),
        maybe(base_off / "normalized_meta.json"),
        maybe(base_on / "freewheel_meta.json"),
        maybe(base_on / "normalized_meta.json"),
        json.loads(DICTIONARY.read_text())["lenses"],
        off_png=args.off_png, on_png=args.on_png,
        off_html=args.off_html, on_html=args.on_html)
    Path(args.out).write_text(html)
    print(f"wrote {args.out} ({len(html):,} chars)")


if __name__ == "__main__":
    main()
