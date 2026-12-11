"""Resolve v3 enrichment entities to canonical IDs, preserving unresolved mentions.

Writes back into each filing bundle:
  enrichment.entity_map   local_id -> {node_id, kind, canonical_id, mention_id, method,...}
  enrichment.relations    resolved relation rows (source_node/relation/target_node)
  enrichment.claims[].about_ids / asserted_by_id (resolved node ids)
  document.filer_id / author_id / attachment_id / addressed_to_id / signatory_ids
  review.resolution       counts + registry path
Also writes gold_v3/resolutions/<sid>.json.
"""
from __future__ import annotations
import json, sys
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.entity_registry import EntityRegistry  # noqa: E402
from lib.roles import canonical_role, norm as role_norm  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
OUT = V3 / "resolutions"
CLAIM_TYPES = {"Claim", "Assumption", "Recommendation"}


def claimish(e):
    return e.get("type") in CLAIM_TYPES or bool(e.get("claim_kind"))


def doc_mentions(b):
    sid = b["submission_id"]; d = b["document"]
    out = []
    def add(field, name, typ, ctx):
        if not name: return
        out.append({"mention_id": f"{sid}:doc:{field}", "doc_id": sid,
                    "local_id": f"doc:{field}", "name": name.strip(),
                    "type": typ, "context": ctx, "kind": "document"})
    add("filer", d.get("filer"), "Organization", "filer")
    add("author", d.get("author"), "Organization", "author of the technical analysis")
    add("attachment", d.get("attachment"), "Document", "attachment / technical report")
    addr = d.get("addressed_to")
    if addr:
        add("addressed_to", addr.split(",")[0].strip(), "Person", "addressee")
    for i, s in enumerate(d.get("signatories") or []):
        add(f"signatory_{i}", s.get("signatory"), "Person",
            f"{s.get('role','')} at {s.get('organization','')}")
        add(f"signatory_org_{i}", s.get("organization"), "Organization",
            f"organization represented by {s.get('signatory','')}")
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--sids", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--web", action="store_true",
                    help="verify new global entities via allowlisted source URLs")
    args = ap.parse_args()
    reg = EntityRegistry(REG, web=args.web)
    reg.seed_known(json.loads((ROOT / "sandbox/dictionary.json").read_text())["known_entities"])
    reg.seed_documents()
    OUT.mkdir(parents=True, exist_ok=True)
    paths = sorted((V3 / "filings").glob("*.filing.json"))
    if args.sids:
        want = set(args.sids.split(","))
        paths = [p for p in paths if p.name.split(".")[0] in want]
    elif not args.all:
        # default: NTIA first
        paths = [p for p in paths if p.name.startswith("1030622877502")]
    for path in paths:
        b = json.loads(path.read_text()); sid = b["submission_id"]
        norm_path = V3 / "enrichment" / sid / "normalized.json"
        if not norm_path.exists():
            print(f"[{sid}] no enrichment; skip"); continue
        norm = json.loads(norm_path.read_text())
        by_local = {e["id"]: e for e in norm["canonical_entities"]}
        # role organization context from the freewheel relations + signatories
        person_org = {}
        for r in norm.get("canonical_relations") or []:
            if r["relation"] in ("REPRESENTS", "ON_BEHALF_OF"):
                a, z = by_local.get(r["source"]), by_local.get(r["target"])
                if a and z and a.get("type") == "Person" and z.get("type") == "Organization":
                    person_org[a["id"]] = z.get("name")
        role_org = {}
        for r in norm.get("canonical_relations") or []:
            if r["relation"] == "HAS_ROLE":
                a, z = by_local.get(r["source"]), by_local.get(r["target"])
                if z and z.get("type") == "Role":
                    if a and a.get("type") == "Person":
                        role_org[z["id"]] = person_org.get(a["id"])
                    elif a and a.get("type") == "Organization":
                        role_org[z["id"]] = a.get("name")
        sig_role_org = {role_norm(x.get("role")): x.get("organization")
                        for x in (b["document"].get("signatories") or [])}
        mentions = []
        for e in norm["canonical_entities"]:
            if claimish(e):
                kind = "claim"
            elif e.get("type") == "Role":
                kind = "role"
            else:
                kind = "entity"
            m = {"mention_id": f"{sid}:{e['id']}", "doc_id": sid,
                 "local_id": e["id"], "name": e.get("name", ""),
                 "type": e.get("type", "Other"),
                 "context": e.get("description", ""),
                 "kind": kind}
            if kind == "claim":
                m["node_id"] = f"claim:{sid}:{e['id']}"
            elif kind == "role":
                org = role_org.get(e["id"]) or sig_role_org.get(role_norm(e.get("name")))
                m["_role_org"] = org
            mentions.append(m)
        dm = doc_mentions(b)
        for m in dm:
            m.setdefault("node_id", None)
        mentions.extend(dm)
        entity_mentions = [m for m in mentions if m["kind"] in ("entity", "document")]
        role_mentions = [m for m in mentions if m["kind"] == "role"]
        print(f"[{sid}] resolving {len(entity_mentions)} entity mentions, "
              f"{len(role_mentions)} roles, "
              f"({sum(1 for m in mentions if m['kind']=='claim')} claims filing-scoped)")
        ctx = f"{b['document'].get('filer')} {b['document'].get('doc_type')} {b['document'].get('date')}"
        resolved = reg.resolve(entity_mentions, doc_context=ctx)
        role_resolved = []
        for m in role_mentions:
            info = canonical_role(m["name"], m.get("_role_org"))
            if info["action"] == "role":
                reg.upsert(info["title"], "Role", canonical_id=info["role_id"],
                           aliases=[m["name"], info["title"]],
                           description=(f"Role at {info['org']}" if info.get("org") else "Role"),
                           source="role_normalizer", confidence=0.8,
                           review_status="candidate")
                role_resolved.append({"mention_id": m["mention_id"],
                                      "canonical_id": info["role_id"],
                                      "organization_name": info.get("org"),
                                      "confidence": 0.8, "method": "role_normalizer",
                                      "review_status": "candidate"})
            elif info["action"] == "reclassify" and info.get("reclassify") == "Organization":
                cid = reg.upsert(info["title"], "Organization",
                                 source="role_reclassify", confidence=0.6,
                                 review_status="candidate")
                role_resolved.append({"mention_id": m["mention_id"],
                                      "canonical_id": cid, "confidence": 0.6,
                                      "method": "role_reclassified",
                                      "review_status": "candidate"})
            else:
                role_resolved.append({"mention_id": m["mention_id"],
                                      "canonical_id": None, "confidence": 0.0,
                                      "method": "role_rejected",
                                      "review_status": "rejected"})
        res_by = {x["mention_id"]: x for x in resolved + role_resolved}
        mention_out = []
        local_to_node = {}
        for m in mentions:
            if m["kind"] == "claim":
                node = m["node_id"]; x = None
            else:
                x = res_by.get(m["mention_id"])
                cid = (x or {}).get("canonical_id")
                node = cid or f"mention:{sid}:{m['local_id']}"
            local_to_node[m["local_id"]] = node
            cid = (x or {}).get("canonical_id")
            c = reg.canonical(cid) if cid else {}
            mention_out.append({
                "mention_id": m["mention_id"], "local_id": m["local_id"],
                "name": m["name"], "type": m.get("type"), "kind": m["kind"],
                "node_id": node,
                "canonical_id": cid,
                "canonical_name": c.get("name"),
                "canonical_type": c.get("type"),
                "canonical_status": c.get("review_status"),
                "organization_name": (x or {}).get("organization_name"),
                "confidence": (x or {}).get("confidence"),
                "method": (x or {}).get("method"),
                "review_status": (x or {}).get("review_status", "claim" if m["kind"]=="claim" else "unresolved"),
            })
        # entity map
        emap = {m["local_id"]: {
            "node_id": m["node_id"], "kind": m["kind"],
            "canonical_id": m["canonical_id"], "mention_id": m["mention_id"],
            "name": m["name"], "type": m.get("type"),
            "confidence": m["confidence"], "method": m["method"],
            "review_status": m["review_status"],
            "canonical_name": m.get("canonical_name"),
            "canonical_type": m.get("canonical_type"),
            "canonical_status": m.get("canonical_status"),
            "organization_name": m.get("organization_name"),
        } for m in mention_out}
        # claims: add resolved about/asserted_by
        for c in b["enrichment"]["claims"]:
            raw = by_local.get(c["claim_id"], {})
            about = [local_to_node.get(x, f"mention:{sid}:{x}") for x in (raw.get("about_ids") or [])]
            asserted = local_to_node.get(raw.get("asserted_by_id") or "")
            c["claim_node_id"] = f"claim:{sid}:{c['claim_id']}"
            c["about_ids"] = about
            c["asserted_by_id"] = asserted
            c["resolution_status"] = emap.get(c["claim_id"], {}).get("review_status", "claim")
        # relations
        rels = []
        seen = set()
        for r in norm.get("canonical_relations") or []:
            s = local_to_node.get(r["source"], f"mention:{sid}:{r['source']}")
            t = local_to_node.get(r["target"], f"mention:{sid}:{r['target']}")
            key = (s, r["relation"], t)
            if key in seen: continue
            seen.add(key)
            rels.append({"source_node": s, "target_node": t,
                         "relation": r["relation"],
                         "confidence": r.get("confidence", 0.7),
                         "evidence": r.get("evidence") or []})
        b["enrichment"]["entity_map"] = emap
        b["enrichment"]["relations"] = rels
        b["enrichment"]["mentions"] = mention_out
        b["enrichment"]["normalized_path"] = str(norm_path)
        # document ids
        d = b["document"]
        def cid(field):
            x = next((m for m in mention_out if m["local_id"] == f"doc:{field}"), None)
            return (x or {}).get("canonical_id")
        d["filer_id"] = cid("filer")
        d["author_id"] = cid("author")
        d["attachment_id"] = cid("attachment")
        d["addressed_to_id"] = cid("addressed_to")
        sig_ids = []
        for i in range(len(d.get("signatories") or [])):
            x = cid(f"signatory_{i}")
            org = cid(f"signatory_org_{i}")
            if x: sig_ids.append(x)
            d["signatories"][i]["entity_id"] = x
            d["signatories"][i]["organization_id"] = org
        d["signatory_ids"] = sig_ids
        counts = {
            "mentions": len(mention_out),
            "claims": sum(1 for m in mention_out if m["kind"] == "claim"),
            "entities": sum(1 for m in mention_out if m["kind"] != "claim"),
            "resolved": sum(1 for m in mention_out if m.get("canonical_id")),
            "unresolved": sum(1 for m in mention_out if m["kind"] != "claim" and not m.get("canonical_id")),
            "new_candidates": sum(1 for m in mention_out if m.get("method") == "llm_new"),
        }
        b["review"]["resolution"] = counts | {"registry": str(REG)}
        path.write_text(json.dumps(b, indent=2, ensure_ascii=False))
        (OUT / f"{sid}.json").write_text(json.dumps({
            "submission_id": sid, "counts": counts,
            "mentions": mention_out,
            "entity_map": emap,
            "relations": rels,
        }, indent=2, ensure_ascii=False))
        print(f"  {counts}")
    print("registry canonicals:", reg.conn.execute("SELECT count(*) FROM canonical").fetchone()[0])


if __name__ == "__main__":
    main()
