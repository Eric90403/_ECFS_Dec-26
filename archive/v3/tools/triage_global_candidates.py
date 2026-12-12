"""Phase 2 triage: bucket global candidates against asserted canonicals.

Reads the registry, computes embeddings for global candidates and asserted
entities of the same type, and writes a decision table (no registry writes).
Guards against false merges: same type only, numeric tokens must agree, and
Persons must share a surname. Default bucket is keep (no auto-assert of
single-mention entities).
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.entity_registry import cos, norm  # noqa: E402
from lib.llm import embed  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
GLOBAL = {"Organization", "Person", "Technology", "SpectrumBand", "Standard",
          "LegalAuthority", "Proceeding"}
MERGE_THRESHOLD = 0.90


def nums(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text or ""))


def surname(name):
    toks = [t for t in norm(name).split() if t not in {"jr", "sr", "ii", "iii", "phd"}]
    return toks[-1] if toks else ""


def embed_texts(texts):
    out = []
    for i in range(0, len(texts), 64):
        out.extend(embed(texts[i:i + 64]))
    return out


def main():
    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    cand_rows = [dict(r) for r in c.execute(
        "SELECT * FROM canonical WHERE review_status IN ('candidate','needs_review')")]
    cands = [r for r in cand_rows if r["type"] in GLOBAL]
    asserts = [dict(r) for r in c.execute(
        "SELECT * FROM canonical WHERE review_status IN ('asserted','web_verified','ecfs_filer_match')")]
    assert_by_type = defaultdict(list)
    for r in asserts:
        assert_by_type[r["type"]].append(r)

    mentions = defaultdict(lambda: {"n": 0, "docs": set(), "ctx": []})
    for m in c.execute("SELECT canonical_id,doc_id,context FROM mention "
                       "WHERE canonical_id IS NOT NULL"):
        x = mentions[m["canonical_id"]]
        x["n"] += 1
        x["docs"].add(m["doc_id"])
        if m["context"]:
            x["ctx"].append(m["context"])

    ctext = {r["id"]: f"{r['name']}. {r['type']}. {r['aliases'] or ''}" for r in cands}
    atext = {r["id"]: f"{r['name']}. {r['type']}. {r['aliases'] or ''}"
             for r in asserts}
    print(f"[triage] embedding {len(ctext)} candidates + {len(atext)} asserted...")
    cvec = dict(zip(ctext, embed_texts(list(ctext.values()))))
    avec = dict(zip(atext, embed_texts(list(atext.values()))))

    table = []
    for r in cands:
        mi = mentions[r["id"]]
        best = (0.0, None)
        for a in assert_by_type.get(r["type"], []):
            s = cos(cvec[r["id"]], avec[a["id"]])
            if s > best[0]:
                best = (s, a)
        score, target = best
        bucket, reason = "keep", "single-mention; no confident duplicate"
        if mi["n"] == 0:
            bucket, reason = "reject", "zero mentions (registry orphan)"
        elif target is not None and score >= MERGE_THRESHOLD:
            nn, tn = nums(r["name"]), nums(target["name"])
            guard = "ok"
            if nn != tn:
                guard = "numeric tokens differ"
            elif r["type"] == "Person" and surname(r["name"]) != surname(target["name"]):
                guard = "surname differs"
            if guard == "ok":
                bucket, reason = "merge", f"cos={score:.3f} same type/numerics"
            else:
                reason = f"near {target['name']!r} but {guard}"
        table.append({
            "id": r["id"], "name": r["name"], "type": r["type"],
            "status": r["review_status"], "source": r["source"],
            "confidence": r["confidence"],
            "mentions": mi["n"], "filings": len(mi["docs"]),
            "docs": sorted(mi["docs"]),
            "context": (mi["ctx"][0][:300] if mi["ctx"] else ""),
            "nearest_id": target["id"] if target else None,
            "nearest_name": target["name"] if target else None,
            "nearest_score": round(score, 3),
            "bucket": bucket, "reason": reason,
        })

    table.sort(key=lambda x: (x["bucket"] != "merge", x["bucket"] != "reject",
                              x["type"], x["name"]))
    counts = Counter(x["bucket"] for x in table)
    report = {"threshold": MERGE_THRESHOLD, "total": len(table),
              "counts": dict(counts), "rows": table}
    (V3 / "global_candidate_triage.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False))

    L = ["# Phase 2 — global candidate triage", "",
         f"{len(table)} global candidates; merge threshold {MERGE_THRESHOLD}.",
         f"Buckets: {dict(counts)}", "",
         "No registry writes. Default is `keep` (no auto-assert of "
         "single-mention entities).", ""]
    for b in ("merge", "reject"):
        rows = [x for x in table if x["bucket"] == b]
        if not rows:
            continue
        L += [f"## {b} proposals ({len(rows)})", "",
              "| type | candidate | mentions | nearest asserted | cos | reason |",
              "|---|---|---:|---|---:|---|"]
        for x in rows:
            L.append(f"| {x['type']} | {x['name'][:60]} | {x['mentions']} | "
                     f"{(x['nearest_name'] or '')[:50]} | {x['nearest_score']} | "
                     f"{x['reason']} |")
        L.append("")
    L += ["## Keep (default)", "",
          "| type | candidate | mentions | nearest asserted | cos |",
          "|---|---|---:|---|---:|"]
    for x in table:
        if x["bucket"] == "keep":
            L.append(f"| {x['type']} | {x['name'][:60]} | {x['mentions']} | "
                     f"{(x['nearest_name'] or '')[:50]} | {x['nearest_score']} |")
    (V3 / "GLOBAL_CANDIDATE_TRIAGE.md").write_text("\n".join(L) + "\n")
    print(f"wrote {V3/'global_candidate_triage.json'} and triage md; {dict(counts)}")


if __name__ == "__main__":
    main()
