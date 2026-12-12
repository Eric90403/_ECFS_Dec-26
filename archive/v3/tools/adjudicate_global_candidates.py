"""Phase 2 triage: LLM-adjudicate plausible candidate/asserted pairs.

Reads global_candidate_triage.json, sends pairs with cosine >= CUTOFF to the
LLM in batches, and writes a full decision table for every global candidate.
No registry writes. Only the provided nearest asserted target may be accepted
as a merge.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.llm import chat, parse_json  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
CUTOFF = 0.80
BATCH = 28
SYSTEM = ("You adjudicate entity identity for an FCC document knowledge graph. "
          "Return only JSON.")


def prompt(rows):
    lines = []
    for i, x in enumerate(rows):
        lines.append(
            f"{i}. candidate={x['name']!r} | type={x['type']} | "
            f"nearest_asserted={x['nearest_name']!r} | cos={x['nearest_score']} | "
            f"context={x['context'][:180]!r}")
    return f"""For each candidate decide its relationship to nearest_asserted.

Decisions:
- "same": candidate and nearest_asserted are the same real-world entity
  (name variant, abbreviation, punctuation/order variant, or known alias).
- "different": they are distinct entities (different organization, person,
  number, subsection, frequency, or product generation).
- "not_entity": candidate is a generic description, not a nameable entity
  (e.g. "5G deployments", "nationwide high-power network").
- "unsure": insufficient evidence.

Rules: never merge different legal subsections (90.353(c) vs (d)), different EO/ITU
numbers, different frequency ranges, different organizations, or a legacy
technology with its successor. Different persons are different.

{chr(10).join(lines)}

Return {{"results":[{{"i":0,"decision":"same|different|not_entity|unsure","reason":"..."}}]}}"""


def main():
    path = V3 / "global_candidate_triage.json"
    triage = json.loads(path.read_text())
    rows = triage["rows"]
    todo = [x for x in rows if x["nearest_name"] and x["nearest_score"] >= CUTOFF]
    print(f"[adjudicate] {len(todo)} pairs (cos>={CUTOFF}) in batches of {BATCH}")
    results = {}
    for start in range(0, len(todo), BATCH):
        batch = todo[start:start + BATCH]
        print(f"  batch {start//BATCH + 1}: {len(batch)} rows")
        resp = chat([{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": prompt(batch)}],
                    max_tokens=4000, temperature=0.0, timeout=300)
        obj = parse_json(resp["content"]) or {}
        got = {r.get("i"): r for r in obj.get("results") or []}
        for i, x in enumerate(batch):
            r = got.get(i) or {}
            results[x["id"]] = {"decision": (r.get("decision") or "unsure").lower(),
                                "reason": r.get("reason", "")}

    decisions = []
    for x in rows:
        r = results.get(x["id"])
        if r is None:
            bucket = "keep"
            reason = f"no close asserted neighbor (cos<{CUTOFF})"
        elif r["decision"] == "same":
            bucket, reason = "merge", r["reason"]
        elif r["decision"] == "not_entity":
            bucket, reason = "reject", r["reason"]
        else:
            bucket, reason = "keep", r["reason"] or r["decision"]
        decisions.append({
            "id": x["id"], "name": x["name"], "type": x["type"],
            "mentions": x["mentions"], "bucket": bucket,
            "target_id": x["nearest_id"] if bucket == "merge" else None,
            "target_name": x["nearest_name"] if bucket == "merge" else None,
            "nearest_score": x["nearest_score"],
            "reason": reason, "context": x["context"],
        })

    counts = {}
    for d in decisions:
        counts[d["bucket"]] = counts.get(d["bucket"], 0) + 1
    report = {"cutoff": CUTOFF, "total": len(decisions), "counts": counts,
              "decisions": decisions}
    (V3 / "global_candidate_decisions.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False))

    L = ["# Phase 2 — global candidate decisions", "",
         f"{len(decisions)} candidates; LLM cutoff cos>={CUTOFF}.",
         f"Buckets: {counts}", ""]
    for b in ("merge", "reject"):
        sel = [d for d in decisions if d["bucket"] == b]
        if not sel:
            continue
        L += [f"## {b} ({len(sel)})", "",
              "| type | candidate | -> target | cos | reason |",
              "|---|---|---|---:|---|"]
        for d in sel:
            L.append(f"| {d['type']} | {d['name'][:55]} | "
                     f"{(d['target_name'] or '')[:45]} | {d['nearest_score']} | "
                     f"{d['reason'][:120]} |")
        L.append("")
    (V3 / "GLOBAL_CANDIDATE_DECISIONS.md").write_text("\n".join(L) + "\n")
    print(f"wrote {V3/'global_candidate_decisions.json'}; {counts}")


if __name__ == "__main__":
    main()
