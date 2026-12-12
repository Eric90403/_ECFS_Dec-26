"""Phase 4 (ECFS source): verify global candidates against the FCC ECFS API.

Strong evidence: exact `filers.name` match (Organization/Person) or docket match
(Proceeding) -> ecfs_filer_match. Weak evidence: free-text `q` hit -> text_hit
(recorded, status unchanged). No auto-assert.

Round-robins the three pass-stored keys (ecfs/key1..3), paced at >=1.1s, rotating
immediately on 429/403. Resumable: results are checkpointed to
ecfs_verification.json; `--chunk N` processes N new candidates per invocation.
`--apply-only` enriches the registry/bundles from the checkpoint. Keys are never
printed.
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from collections import Counter
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))
from lib.fetch import BASE_HEADERS  # noqa: E402

V3 = Path("/mnt/data/_ECFS_/gold_v3")
REG = V3 / "entity_registry.sqlite"
OUT = V3 / "ecfs_verification.json"
BASE = "https://publicapi.fcc.gov/ecfs"
GLOBAL = {"Organization", "Person", "Technology", "SpectrumBand", "Standard",
          "LegalAuthority", "Proceeding"}
KEY_NAMES = ["ecfs/key1", "ecfs/key2", "ecfs/key3"]


def load_keys():
    keys, names = [], []
    for p in KEY_NAMES:
        r = subprocess.run(["pass", "show", p], capture_output=True, text=True, timeout=60)
        k = r.stdout.rstrip("\n") if r.returncode == 0 else ""
        if k and k not in keys:
            keys.append(k)
            names.append(p)
    return keys, names


def clean(s):
    return re.sub(r"\s+", " ", (s or "").strip()).casefold()


def query_for(r):
    if r["type"] == "Proceeding":
        m = re.search(r"(?:RM-)?\d{2,5}-\d{1,4}", r["name"] or "")
        return ("proceeding", m.group(0)) if m else ("text", r["name"])
    if r["type"] in ("Organization", "Person"):
        return "filer", r["name"]
    return "text", r["name"]


def raw_get(url, timeout=30):
    argv = ["curl", "-s", "-m", str(timeout), "--compressed", "-w", "\\n%{http_code}",
            "-L", url]
    for k, v in BASE_HEADERS.items():
        argv.insert(-2, "-H")
        argv.insert(-2, f"{k}: {v}")
    proc = subprocess.run(argv, capture_output=True, timeout=timeout + 5)
    body, sep, tail = proc.stdout.rpartition(b"\n")
    status = int(tail) if sep and tail.strip().isdigit() else None
    return status, (body if sep else proc.stdout)


def call(path, keys, state):
    last = None
    for _ in range(len(keys) * 2):
        key = keys[state["i"] % len(keys)]
        state["i"] += 1
        sep = "&" if "?" in path else "?"
        url = BASE + path + sep + "api_key=" + urllib.parse.quote(key)
        time.sleep(1.1)
        status, body = raw_get(url)
        last = status
        if status == 429:
            continue
        if status == 403 and (b"API_KEY_MISSING" in body or b"Access Denied" in body):
            continue
        if status and 200 <= status < 300:
            text = body.decode("utf-8", "replace")
            if text.lstrip().startswith(("{", "[")):
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    pass
        time.sleep(2)
    raise RuntimeError(f"failed after key rotations (last status {last})")


def evaluate(kind, rows, name):
    if kind == "proceeding":
        if rows:
            r = rows[0]
            return "verified", {"id_proceeding": r.get("id_proceeding"),
                                "description": r.get("description"),
                                "ref": f"proceeding:{r.get('name') or ''}"}
        return "none", {}
    if kind == "filer":
        target = clean(name)
        for r in rows:
            filers = [clean(f.get("name")) for f in (r.get("filers") or [])]
            if target in filers:
                procs = [p.get("name") for p in (r.get("proceedings") or [])]
                return "verified", {"id_submission": r.get("id_submission"),
                                    "proceedings": procs,
                                    "ref": f"filing:{r.get('id_submission')}"}
        return "none", {}
    if rows:
        r = rows[0]
        return "text_hit", {"id_submission": r.get("id_submission"),
                            "filers": [f.get("name") for f in (r.get("filers") or [])][:3]}
    return "none", {}


def verify_one(r, keys, state):
    kind, q = query_for(r)
    if kind == "proceeding":
        data = call(f"/proceedings?name={urllib.parse.quote(q)}&limit=3", keys, state)
        status, ev = evaluate("proceeding", data.get("proceeding") or [], r["name"])
        if status != "verified":
            data = call(f"/filings?q={urllib.parse.quote(chr(34)+q+chr(34))}&limit=1",
                        keys, state)
            s2, e2 = evaluate("text", data.get("filing") or [], r["name"])
            if s2 == "text_hit":
                return kind, q, s2, e2
        return kind, q, status, ev
    if kind == "filer":
        data = call(f"/filings?filers.name={urllib.parse.quote(q)}&limit=3", keys, state)
        status, ev = evaluate("filer", data.get("filing") or [], r["name"])
        if status == "verified":
            return kind, q, status, ev
        base = re.sub(r"\s*\([^)]*\)\s*$", "", r["name"] or "").strip()
        for qq in dict.fromkeys([base, r["name"]]):
            if not qq:
                continue
            data = call(f"/filings?q={urllib.parse.quote(chr(34)+qq+chr(34))}&limit=1",
                        keys, state)
            s2, e2 = evaluate("text", data.get("filing") or [], r["name"])
            if s2 == "text_hit":
                return kind, qq, s2, e2
        return kind, q, "none", {}
    data = call(f"/filings?q={urllib.parse.quote(chr(34)+q+chr(34))}&limit=1", keys, state)
    status, ev = evaluate("text", data.get("filing") or [], r["name"])
    return kind, q, status, ev


def write_reports(results, key_names):
    counts = Counter(x["status"] for x in results)
    report = {"source": "fcc_ecfs_api", "keys": key_names, "counts": dict(counts),
              "queries": dict(Counter(x["query_kind"] for x in results)),
              "results": results}
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    L = ["# Phase 4 — ECFS API verification", "",
         f"candidates verified: {len(results)}; keys: {', '.join(key_names)}; "
         f"counts={dict(counts)}", "",
         "Strong = exact ECFS filer or docket match (`ecfs_filer_match`). "
         "Text hit = term appears in ECFS (`text_hit`, status unchanged).", "",
         "| type | candidate | status | query | evidence |", "|---|---|---|---|---|"]
    for x in results:
        ev = x.get("ref") or x.get("id_submission") or x.get("id_proceeding") or ""
        L.append(f"| {x['type']} | {x['name'][:55]} | {x['status']} | "
                 f"{x['query_kind']}:{x['query'][:35]} | {ev} |")
    (V3 / "ECFS_VERIFICATION.md").write_text("\n".join(L) + "\n")


def strong(x):
    if x["status"] != "verified":
        return False
    if x["type"] == "Person":
        return "25-110" in (x.get("proceedings") or [])
    return True


def ref_of(x):
    return x.get("ref") or (f"filing:{x['id_submission']}" if x.get("id_submission") else "")


def final_status(x):
    if x["status"] == "verified" and not strong(x):
        return "ecfs_filer_other"
    return x["status"]


def apply_results(results):
    c = sqlite3.connect(REG)
    cols = {r[1] for r in c.execute("PRAGMA table_info(canonical)")}
    for col in ("verification_status", "verification_source", "verification_ref",
                "verified_at"):
        if col not in cols:
            c.execute(f"ALTER TABLE canonical ADD COLUMN {col} TEXT")
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    for x in results:
        c.execute("UPDATE canonical SET verification_status=?, "
                  "verification_source='fcc_ecfs_api', verification_ref=?, "
                  "verified_at=? WHERE id=?",
                  (final_status(x), ref_of(x), now, x["id"]))
    verified = [x for x in results if strong(x)]
    for x in verified:
        c.execute("UPDATE canonical SET review_status='ecfs_filer_match', "
                  "source='ecfs_api', confidence=max(coalesce(confidence,0),0.9) "
                  "WHERE id=?", (x["id"],))
    c.commit()
    meta = {}
    for x in results:
        meta[x["id"]] = {
            "canonical_status": "ecfs_filer_match" if strong(x) else x["review_status"],
            "verification_status": final_status(x),
            "verification_source": "fcc_ecfs_api",
            "verification_ref": ref_of(x),
        }
    c.close()
    stats = {k: 0 for k in ("canonical_id", "source_node", "target_node",
                            "asserted_by_id", "filer_id", "author_id",
                            "attachment_id", "addressed_to_id", "about_ids",
                            "signatory_ids")}
    changed = 0
    paths = sorted((V3 / "filings").glob("*.filing.json")) + \
        sorted((V3 / "resolutions").glob("*.json"))
    for p in paths:
        b = json.loads(p.read_text())
        before = json.dumps(b, sort_keys=True)
        sync_verification(b, meta, stats)
        if json.dumps(b, sort_keys=True) != before:
            changed += 1
            p.write_text(json.dumps(b, indent=2, ensure_ascii=False))
    print(f"applied {len(verified)} ecfs_filer_match; evidence for {len(results)}; "
          f"synced {changed}/{len(paths)} files")


def sync_verification(o, meta, stats):
    if isinstance(o, dict):
        cid = o.get("canonical_id")
        if isinstance(cid, str) and cid in meta:
            m = meta[cid]
            o["canonical_status"] = m["canonical_status"]
            o["verification_status"] = m["verification_status"]
            o["verification_source"] = m["verification_source"]
            o["verification_ref"] = m["verification_ref"]
            stats["canonical_id"] += 1
        for v in list(o.values()):
            sync_verification(v, meta, stats)
    elif isinstance(o, list):
        for x in o:
            sync_verification(x, meta, stats)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunk", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--apply-only", action="store_true")
    args = ap.parse_args()

    c = sqlite3.connect(REG)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        "SELECT id,name,type,review_status FROM canonical "
        "WHERE review_status IN ('candidate','needs_review')")]
    cands = [r for r in rows if r["type"] in GLOBAL]
    c.close()
    keys, key_names = load_keys()
    print(f"candidates={len(cands)} keys={len(keys)} ({', '.join(key_names)})")

    existing = []
    if not args.reset and OUT.exists():
        try:
            existing = json.loads(OUT.read_text()).get("results") or []
        except Exception:
            existing = []
    done = {x["id"] for x in existing if x.get("status") not in ("error",)}
    todo = [x for x in cands if x["id"] not in done]
    print(f"already={len(done)} todo={len(todo)}")

    if args.apply_only:
        apply_results(existing)
        return 0
    if args.dry_run:
        for r in todo[:15]:
            print(" ", r["type"], r["name"][:55], "->", query_for(r))
        return 0
    if not keys:
        print("GATE: no ECFS keys available from pass")
        return 2
    if args.chunk:
        todo = todo[:args.chunk]

    by_id = {x["id"]: x for x in existing}
    state = {"i": 0}
    for n, r in enumerate(todo, 1):
        try:
            kind, q, status, ev = verify_one(r, keys, state)
        except Exception as exc:  # noqa: BLE001
            kind, q = query_for(r)
            status, ev = "error", {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
        by_id[r["id"]] = {**r, "query_kind": kind, "query": q, "status": status, **ev}
        if n % 20 == 0 or n == len(todo):
            write_reports(list(by_id.values()), key_names)
            print(f"  {n}/{len(todo)} {dict(Counter(x['status'] for x in by_id.values()))}")
    write_reports(list(by_id.values()), key_names)
    print(f"wrote {OUT}; {dict(Counter(x['status'] for x in by_id.values()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
