"""Build the final sandbox graph, stats, and a deterministic force layout."""
from __future__ import annotations

import math
import random
from collections import Counter, defaultdict

CLAIM_TYPES = {"Claim", "Assumption", "Recommendation"}
CLAIM_EDGE_RELATIONS = {"ABOUT", "ASSERTED_BY", "CHALLENGES", "IN_TOPIC"}

PALETTE = [
    "#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6",
    "#ec4899", "#14b8a6", "#f97316", "#6366f1", "#22c55e", "#e11d48",
    "#06b6d4", "#a855f7", "#84cc16", "#eab308", "#f43f5e", "#3b82f6",
    "#059669", "#d946ef", "#64748b", "#b45309",
]


def type_colors(types):
    ordered = sorted(types)
    return {t: PALETTE[i % len(PALETTE)] for i, t in enumerate(ordered)}


def _claimish(entity):
    return (entity.get("type") in CLAIM_TYPES
            or bool(entity.get("claim_kind")))


def build_graph(normalized: dict, freewheel: dict, dictionary: dict,
                meta: dict, gold: dict) -> dict:
    entities = normalized["canonical_entities"]
    by_id = {e["id"]: e for e in entities}

    # --- synthetic filing node if the LLM did not name one ------------------
    filing_id = None
    for e in entities:
        if e.get("type") == "Document" and any(
                k in (e.get("name") or "").lower()
                for k in ("ex parte", "letter", "communication")):
            filing_id = e["id"]
            break
    if filing_id is None:
        filing_id = "__doc__"
        by_id[filing_id] = {
            "id": filing_id, "name": meta.get("title") or "This filing",
            "type": "Document", "subtype": meta.get("type", ""),
            "aliases": [], "description": meta.get("summary", ""),
            "member_ids": [], "claim_kind": "", "about_ids": [],
            "asserted_by_id": None, "challenges_ids": [], "topic_ids": [],
            "evidence": [],
        }
        entities = entities + [by_id[filing_id]]

    # --- edges --------------------------------------------------------------
    edges = []
    seen = set()

    def add_edge(src, rel, tgt, *, confidence=0.7, evidence=None, kind=None,
                 member_count=1, note=""):
        if not src or not tgt or src == tgt:
            return
        if src not in by_id or tgt not in by_id:
            return
        key = (src, rel, tgt)
        if key in seen:
            return
        seen.add(key)
        if kind is None:
            kind = "claim" if rel in CLAIM_EDGE_RELATIONS else "relation"
        edges.append({
            "source": src, "target": tgt, "relation": rel,
            "confidence": confidence, "evidence": evidence or [],
            "kind": kind, "member_count": member_count, "note": note,
        })

    for rel in normalized.get("canonical_relations", []):
        add_edge(rel["source"], rel["relation"], rel["target"],
                 confidence=rel.get("confidence", 0.7),
                 evidence=rel.get("evidence") or [],
                 member_count=max(1, len(rel.get("member_ids") or [])),
                 note=rel.get("note", ""))

    for e in entities:
        if not _claimish(e):
            continue
        for tgt in e.get("about_ids") or []:
            add_edge(e["id"], "ABOUT", tgt, kind="claim",
                     evidence=e.get("evidence") or [])
        if e.get("asserted_by_id"):
            add_edge(e["id"], "ASSERTED_BY", e["asserted_by_id"], kind="claim")
        for tgt in e.get("challenges_ids") or []:
            add_edge(e["id"], "CHALLENGES", tgt, kind="claim")
        for tgt in e.get("topic_ids") or []:
            add_edge(e["id"], "IN_TOPIC", tgt, kind="claim")

    doc = normalized.get("document") or {}
    for tgt in doc.get("filer_ids") or []:
        add_edge(filing_id, "SUBMITTED_BY", tgt, kind="relation")
    for tgt in doc.get("author_ids") or []:
        add_edge(filing_id, "AUTHORED", tgt, kind="relation")
    for tgt in doc.get("recipient_ids") or []:
        add_edge(filing_id, "RECEIVED_BY", tgt, kind="relation")
    for tgt in doc.get("proceeding_ids") or []:
        add_edge(filing_id, "PART_OF", tgt, kind="relation")

    # --- degrees / radii ----------------------------------------------------
    degree = Counter()
    for ed in edges:
        degree[ed["source"]] += 1
        degree[ed["target"]] += 1

    types = {e.get("type") or "Other" for e in entities}
    colors = type_colors(types)
    raw_names = {e["id"]: e.get("name", "") for e in freewheel.get("entities", [])}

    nodes = []
    for e in entities:
        d = degree[e["id"]]
        claimish = _claimish(e)
        base = 5.0 if claimish else 8.0
        r = base + min(16.0, 2.0 * math.sqrt(d + 1))
        nodes.append({
            **e,
            "degree": d,
            "r": round(r, 1),
            "color": colors.get(e.get("type") or "Other", "#64748b"),
            "claimish": claimish,
            "member_names": [raw_names.get(m, m)
                             for m in (e.get("member_ids") or [])],
        })

    has_sections = any(n.get("sections") for n in nodes)
    if len(nodes) > 200 and has_sections:
        positions, layout, section_cells = section_grid_layout(
            nodes, edges, width=1500, height=1080, cols=3)
    else:
        positions = force_layout(
            [n["id"] for n in nodes], [(e["source"], e["target"]) for e in edges],
            [n["type"] for n in nodes],
            radii={n["id"]: n["r"] for n in nodes},
            width=1400, height=950,
            iterations=650 if len(nodes) < 150 else 420, seed=11)
        layout = {"width": 1400, "height": 950}
        section_cells = []
    for n in nodes:
        x, y = positions.get(n["id"], (0.0, 0.0))
        n["x"] = round(x, 1)
        n["y"] = round(y, 1)

    stats = compute_stats(nodes, edges, normalized, dictionary, gold)
    return {
        "meta": meta,
        "nodes": nodes,
        "edges": edges,
        "stats": stats,
        "registry": {
            "type_map": normalized.get("type_map") or {},
            "relation_map": normalized.get("relation_map") or {},
            "new_types": normalized.get("new_types") or [],
            "new_relations": normalized.get("new_relations") or [],
            "notes": normalized.get("notes") or [],
            "seed_types": [t["name"] for t in dictionary.get("entity_types", [])],
            "seed_relations": [r["name"] for r in dictionary.get("relation_types", [])],
        },
        "lenses": dictionary.get("lenses") or [],
        "layout": layout,
        "section_cells": section_cells,
        "type_colors": colors,
        "gold": gold,
        "compare": compare_stats(nodes, edges, gold),
    }


def compute_stats(nodes, edges, normalized, dictionary, gold):
    by_type = Counter(n.get("type") or "Other" for n in nodes)
    by_relation = Counter(e["relation"] for e in edges)
    claims = [n for n in nodes if _claimish(n)]
    claims_by_kind = Counter(
        (n.get("claim_kind") or n.get("type") or "claim") for n in claims)
    topics = [n for n in nodes if n.get("type") == "Topic"]
    seed_types = {t["name"] for t in dictionary.get("entity_types", [])}
    seed_relations = {r["name"] for r in dictionary.get("relation_types", [])}
    new_types = [t for t in by_type if t not in seed_types]
    new_relations = [r for r in by_relation if r not in seed_relations]
    evidence = sum(len(n.get("evidence") or []) for n in nodes)
    evidence += sum(len(e.get("evidence") or []) for e in edges)
    merged = [n for n in nodes if len(n.get("member_ids") or []) > 1]
    return {
        "n_nodes": len(nodes),
        "n_edges": len(edges),
        "n_claims": len(claims),
        "n_assumptions": sum(1 for n in claims
                             if (n.get("claim_kind") or "").startswith("assum")
                             or n.get("type") == "Assumption"),
        "n_recommendations": sum(1 for n in claims
                                 if n.get("type") == "Recommendation"
                                 or (n.get("claim_kind") or "").startswith("recommend")),
        "n_topics": len(topics),
        "n_orgs": by_type.get("Organization", 0),
        "n_people": by_type.get("Person", 0),
        "n_tech": by_type.get("Technology", 0),
        "n_bands": by_type.get("SpectrumBand", 0),
        "n_standards": by_type.get("Standard", 0),
        "n_metrics": by_type.get("Metric", 0),
        "n_documents": by_type.get("Document", 0),
        "n_proceedings": by_type.get("Proceeding", 0),
        "n_types": len(by_type),
        "n_relations": len(by_relation),
        "n_new_types": len(new_types),
        "n_new_relations": len(new_relations),
        "new_types": new_types,
        "new_relations": new_relations,
        "n_merged": len(merged),
        "n_evidence": evidence,
        "by_type": dict(by_type.most_common()),
        "by_relation": dict(by_relation.most_common()),
        "claims_by_kind": dict(claims_by_kind.most_common()),
        "top_degree": sorted(
            ({"id": n["id"], "name": n["name"], "type": n.get("type"),
              "degree": n["degree"]} for n in nodes),
            key=lambda x: -x["degree"])[:12],
        "gold": gold,
    }


def compare_stats(nodes, edges, gold):
    by_type = Counter(n.get("type") or "Other" for n in nodes)
    claims = [n for n in nodes if _claimish(n)]
    return {
        "current": {
            "positions": gold.get("positions", 0),
            "arguments": gold.get("arguments", 0),
            "issues": gold.get("issues", 0),
            "evidence_spans": gold.get("evidence_spans", 0),
            "stance_conflicts": gold.get("stance_conflicts", 0),
        },
        "freewheel": {
            "entities": len(nodes),
            "relations": len(edges),
            "claims": len(claims),
            "assumptions": sum(1 for n in claims if n.get("type") == "Assumption"
                               or (n.get("claim_kind") or "").startswith("assum")),
            "recommendations": sum(1 for n in claims
                                   if n.get("type") == "Recommendation"
                                   or (n.get("claim_kind") or "").startswith("recommend")),
            "topics": by_type.get("Topic", 0),
            "organizations": by_type.get("Organization", 0),
            "people": by_type.get("Person", 0),
            "technologies": by_type.get("Technology", 0),
            "bands": by_type.get("SpectrumBand", 0),
            "standards": by_type.get("Standard", 0),
            "metrics": by_type.get("Metric", 0),
            "documents": by_type.get("Document", 0),
            "proceedings": by_type.get("Proceeding", 0),
            "methods": by_type.get("Method", 0),
            "quantities": by_type.get("Quantity", 0),
        },
    }


# --------------------------------------------------------------------------- #
# force layout (Fruchterman-Reingold, pure python, deterministic)
# --------------------------------------------------------------------------- #
def section_grid_layout(nodes, edges, *, width=1500, height=1080, cols=3):
    groups = defaultdict(list)
    for n in nodes:
        secs = n.get("sections") or []
        groups[secs[0] if secs else "__global__"].append(n)
    keys = sorted(groups, key=lambda k: (k == "__global__", k))
    rows = max(1, math.ceil(len(keys) / cols))
    cell_w, cell_h = width / cols, height / rows
    positions = {}
    section_cells = []
    for idx, key in enumerate(keys):
        row, col = divmod(idx, cols)
        x0, y0 = col * cell_w, row * cell_h
        group = groups[key]
        gids = {n["id"] for n in group}
        sub_edges = [(e["source"], e["target"]) for e in edges
                     if e["source"] in gids and e["target"] in gids]
        sub_pos = force_layout(
            [n["id"] for n in group], sub_edges,
            [n["type"] for n in group],
            radii={n["id"]: n["r"] for n in group},
            width=cell_w - 24, height=cell_h - 44,
            iterations=260, seed=11 + idx, margin=26)
        for nid, (x, y) in sub_pos.items():
            positions[nid] = (x0 + 12 + x, y0 + 30 + y)
        section_cells.append({"id": key, "x": round(x0, 1),
                              "y": round(y0, 1), "w": round(cell_w, 1),
                              "h": round(cell_h, 1)})
    return positions, {"width": width, "height": height}, section_cells


def force_layout(node_ids, edges, groups, *, radii=None, width, height,
                 iterations=650, seed=11, margin=80.0):
    n = len(node_ids)
    if n == 0:
        return {}
    radii = radii or {nid: 8.0 for nid in node_ids}
    rnd = random.Random(seed)
    pos = {}
    for i, nid in enumerate(node_ids):
        angle = 2 * math.pi * i / n
        radius = 0.40 * min(width, height) * (0.55 + 0.45 * rnd.random())
        pos[nid] = [math.cos(angle) * radius, math.sin(angle) * radius]

    k = math.sqrt((width * height) / max(n, 1)) * 0.95
    adjacency = [(s, t) for s, t in edges if s in pos and t in pos]
    for it in range(iterations):
        disp = {nid: [0.0, 0.0] for nid in node_ids}
        for i in range(n):
            a = node_ids[i]
            ax, ay = pos[a]
            for j in range(i + 1, n):
                b = node_ids[j]
                bx, by = pos[b]
                dx = ax - bx
                dy = ay - by
                d2 = dx * dx + dy * dy
                if d2 < 0.01:
                    dx = rnd.uniform(-0.1, 0.1)
                    dy = rnd.uniform(-0.1, 0.1)
                    d2 = dx * dx + dy * dy
                d = math.sqrt(d2)
                f = k * k / d
                ux, uy = dx / d * f, dy / d * f
                disp[a][0] += ux
                disp[a][1] += uy
                disp[b][0] -= ux
                disp[b][1] -= uy
        for s, t in adjacency:
            ax, ay = pos[s]
            bx, by = pos[t]
            dx = ax - bx
            dy = ay - by
            d = math.sqrt(dx * dx + dy * dy) or 0.01
            f = d * d / k
            ux, uy = dx / d * f, dy / d * f
            disp[s][0] -= ux
            disp[s][1] -= uy
            disp[t][0] += ux
            disp[t][1] += uy
        for nid in node_ids:
            disp[nid][0] += -pos[nid][0] * 0.002
            disp[nid][1] += -pos[nid][1] * 0.002
        temp = (1 - it / iterations) * (width / 9) + 0.5
        for nid in node_ids:
            dx, dy = disp[nid]
            d = math.sqrt(dx * dx + dy * dy) or 0.01
            step = min(d, temp)
            pos[nid][0] += dx / d * step
            pos[nid][1] += dy / d * step

    # collision resolution: keep node circles and labels from stacking
    for _ in range(90):
        moved = False
        for i in range(n):
            a = node_ids[i]
            ax, ay = pos[a]
            for j in range(i + 1, n):
                b = node_ids[j]
                bx, by = pos[b]
                dx = ax - bx
                dy = ay - by
                d = math.sqrt(dx * dx + dy * dy) or 0.01
                min_d = radii.get(a, 8.0) + radii.get(b, 8.0) + 14.0
                if d < min_d:
                    push = (min_d - d) * 0.5
                    ux, uy = dx / d, dy / d
                    pos[a][0] += ux * push
                    pos[a][1] += uy * push
                    pos[b][0] -= ux * push
                    pos[b][1] -= uy * push
                    ax, ay = pos[a]
                    moved = True
        if not moved:
            break

    # robust scaling: ignore a few outliers so the main cluster fills the frame
    xs = sorted(p[0] for p in pos.values())
    ys = sorted(p[1] for p in pos.values())
    def q(vals, frac):
        return vals[min(len(vals) - 1, max(0, int((len(vals) - 1) * frac)))]
    minx, maxx = q(xs, 0.02), q(xs, 0.98)
    miny, maxy = q(ys, 0.02), q(ys, 0.98)
    spanx = max(maxx - minx, 1.0)
    spany = max(maxy - miny, 1.0)
    for nid, (x, y) in pos.items():
        x = min(max(x, minx), maxx)
        y = min(max(y, miny), maxy)
        pos[nid] = (margin + (x - minx) / spanx * (width - 2 * margin),
                    margin + (y - miny) / spany * (height - 2 * margin))
    return pos
