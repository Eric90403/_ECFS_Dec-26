"""Tier 2 fetch: per-docket filing summaries -> append-only raw cache.

Walk key (v2, 2026-11-28): sort/filter on date_SUBMISSION, not
date_received. Reason: ECFS/ES enforces offset+limit <= 10000 ("Parameters
incorrectly formatted" text body past that), and comment-deadline batches
share one identical date_received timestamp (16-106 had a 10k+ block) — a
date_received walk cannot drain those blocks. date_submission is
distinct per filing, so identical-timestamp blocks stay small and the
offset-cap never binds on the watermark walk.

Drain cascade for a tail identical-timestamp block:
  offset paging in exact [ts,ts] window -> if offset would exceed the 10k
  cap, switch the drain to date_disseminated watermark -> if that also
  collapses, loud failure (records skipped must be visible, never silent).

Raw JSONL per docket per run day + .state.json for resume. Append-only;
duplicate lines across strategies are fine (loader MERGEs by submission_id).

Usage: fetch_filings_docket.py 02-278 [03-185 ...]
       fetch_filings_docket.py --starter
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.fetch import fetch_json, FetchError

STARTER_DOCKETS = [
    # corpus dockets (auction lineage — the /mnt/data workspaces)
    "03-185", "15-137", "12-268", "12-269", "14-252", "14-191", "15-78",
    "17-314", "24-626",
]
# D41 owner purge (2026-11-28): out-of-scope volume picks REMOVED from the
# queue, raw cache AND graph: 18-152 (CG net-neutrality), 16-106 (WC CPNI
# privacy), 96-45 (CC universal service), 02-278 (CG TCPA — campaign
# spot-check target retired with D38), 14-57 + 15-149 (Comcast/TWC merger
# dockets). D41 addendum (same night): 16-42 (MB nav devices — de-emphasized
# topic) and 26-131 (MB Disney/ABC early license renewals — applications
# docket, not policy rulemaking) also purged. NOT in any fetch list;
# re-adding requires an owner decision.
# >1M monsters never queued (D22): 17-108, 14-28.

# MB/broadcast priority (D39: CFR-backed derivation, owner-directed 2026-11-28
# evening). Tier 1 = broadcast ownership limits + Quadrennial Reviews — the
# current QRR (22-459, Dec 17 2026 Open Meeting watch) and its full lineage.
# Tier 2 = TV broadcast technical. Tier 3 = cable/MVPD.
# Removed per owner 2026-11-28 (D39 amendment): 95-184 inside wiring and the
# part 79 accessibility set (11-43, 11-154, 95-176) — de-scoped entirely.
MB_PRIORITY_DOCKETS = [
    # ownership / Quadrennial Review lineage (ranked)
    "22-459",   # 2022 QRR — CURRENT, R&O pending (FCC 25-64 NPRM, 90 FR 51291)
    "18-349",   # 2018 QRR
    "14-50",    # 2014 QRR (NOT 14-57 = Comcast/TWC merger; NOT 14-28 = Open Internet)
    "09-182",   # 2010 QRR (+ 07-294 companion below)
    "02-277",   # 2002 biennial ownership review
    "06-121",   # 2006 QRR (moved from starter tail — completes the QRR lineage)
    "07-294",   # ownership diversification
    "01-235",   # broadcast/newspaper cross-ownership
    "04-256",   # JSA attribution
    "00-244",   # definition of radio markets (local ownership)
    "99-360",   # TV public interest obligations
    # TV broadcast technical
    "87-268", "16-142", "98-120", "00-167", "00-39", "01-75", "93-177",
    # cable / MVPD
    "05-311", "92-260", "92-264", "00-96",
]
# Owner de-emphasized (2026-11-28): 13-249 AM radio, 05-231 part 79 captioning,
# 97-80 nav devices, 00-67 Plug&Play, 99-25 LPFM — NOT queued unless re-scoped.
# Owner removed (2026-11-28): 95-184, 11-43, 11-154, 95-176 — de-scoped.
# 06-121 was already in STARTER_DOCKETS; moved into tier 1 so the --priority
# pass covers the full QRR lineage (main() dedupes it on --starter).

WALK_FIELD = "date_submission"
DRAIN_FALLBACKS = ["date_disseminated"]
LTE_SENTINEL = "2999-12-31T00:00:00.000Z"
OFFSET_CAP = 9900  # ES max_result_window 10000 with limit 100

def to_utc(ts: str) -> str:
    """Canonical UTC ms-precision form of an ECFS timestamp (records mix Z
    and -04:00/-05:00 offsets; the API compares in UTC)."""
    s = (ts or "").strip()
    if not s:
        return ""
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

def ts_plus_1ms(ts: str) -> str:
    dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    return (dt + timedelta(milliseconds=1)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

def docket_dir(docket: str) -> tuple[Path, Path]:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    d = config.RAW_ROOT / "ecfs-filings" / docket
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{day}.jsonl", d / f"{day}.state.json"

def _query(docket: str, sort_field: str, gte: str | None, lte: str,
           date_field: str, offset: int, limit: int) -> list:
    params = (f"proceedings.name={docket}&sort={sort_field},ASC"
              f"&limit={limit}&offset={offset}")
    if gte is not None:  # [gte] only works paired with [lte]
        params += f"&{date_field}=%5Bgte%5D{gte}%5Blte%5D{lte}"
    return fetch_json(f"{config.ECFS_BASE}/filings?{params}").get("filing") or []

def fetch_docket(docket: str) -> None:
    out, state_file = docket_dir(docket)
    state = {"watermark": None, "records": 0, "docket": docket}
    if state_file.exists():
        state = json.loads(state_file.read_text())
        # done only means the window drained AS OF the last run — a later run
        # re-walks from the watermark to pick up new filings (D26); duplicates
        # in the append-only cache are fine (loader MERGEs by submission_id).
        # A watermark from a different walk field is meaningless — reset it.
        if state.get("walk") not in (None, WALK_FIELD):
            state["watermark"] = None
        state["done"] = False
    state["walk"] = WALK_FIELD
    limit = config.PAGE_LIMIT
    fh = out.open("a")

    def write(recs):
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        state["records"] += len(recs)

    def save_state():
        state_file.write_text(json.dumps(state) + "\n")

    try:
        while True:
            wm = state["watermark"]
            recs = _query(docket, WALK_FIELD, wm, LTE_SENTINEL, WALK_FIELD, 0, limit)
            if not recs:
                state["done"] = True
                break
            write(recs)
            ts_last = max(to_utc(r.get(WALK_FIELD)) for r in recs)
            n_last = sum(1 for r in recs if to_utc(r.get(WALK_FIELD)) == ts_last)
            # drain the trailing identical-timestamp block
            drain_field = WALK_FIELD
            off = n_last
            while True:
                block = _query(docket, WALK_FIELD, ts_last, ts_last,
                               WALK_FIELD, off, limit)
                if not block:
                    break
                write(block)
                off += len(block)
                if off > OFFSET_CAP:
                    # offset cap reached: drain this block by the fallback
                    # field's distinct timestamps instead (block filter stays
                    # date_submission == ts_last, so the watermark still
                    # advances on the walk field)
                    for fb in DRAIN_FALLBACKS:
                        ok, _fb_wm = _drain_by_field(docket, ts_last, fb, limit, write)
                        if ok is not None:
                            break
                    else:
                        raise RuntimeError(
                            f"{docket}: block at {ts_last} exceeds offset cap and"
                            f" fallback drains {DRAIN_FALLBACKS} produced no records"
                            " — do NOT proceed silently; block records are skipped")
                    break
            state["watermark"] = ts_plus_1ms(ts_last)
            if state["records"] % (limit * 100) == 0:
                save_state()
                print(f"{docket}: {state['records']} records (wm {ts_last})")
            if len(recs) < limit and n_last < limit:
                state["done"] = True
                break
            if state["records"] > config.EXCLUDE_FILING_CAP:
                raise RuntimeError(
                    f"{docket} exceeded {config.EXCLUDE_FILING_CAP} records —"
                    " stop per plan exclusion rule")
    finally:
        fh.close()
        save_state()
    print(f"{docket}: done, {state['records']} records -> {out}")

def _drain_by_field(docket: str, ts: str, field: str, limit: int, write) -> tuple[bool | None, str | None]:
    """Drain a stuck walk-field block by a fallback field's watermark.
    Block filter stays on the walk field (date_submission == ts).
    Returns (True, last_ts) on success, (None, None) if no records."""
    fb_wm = None
    got_any = False
    stalls = 0
    while True:
        params = (f"proceedings.name={docket}&sort={field},ASC&limit={limit}&offset=0"
                  f"&{WALK_FIELD}=%5Bgte%5D{ts}%5Blte%5D{ts}")
        if fb_wm:
            params += f"&{field}=%5Bgte%5D{fb_wm}%5Blte%5D{LTE_SENTINEL}"
        else:
            params += f"&{field}=%5Bgte%5D0001-01-01T00:00:00.000Z%5Blte%5D{LTE_SENTINEL}"
        recs = fetch_json(f"{config.ECFS_BASE}/filings?{params}").get("filing") or []
        if not recs:
            return (None if not got_any else True), fb_wm
        got_any = True
        write(recs)
        new_wm = ts_plus_1ms(max(to_utc(r.get(field)) for r in recs))
        if new_wm == fb_wm:
            stalls += 1
            if stalls > 100:
                raise RuntimeError(
                    f"{docket}: fallback drain on {field} stalled — identical"
                    f" timestamps beyond cap; records would be skipped silently")
        fb_wm = new_wm

def main():
    args = sys.argv[1:]
    if args and args[0] == "--starter":
        dockets = STARTER_DOCKETS + [d for d in MB_PRIORITY_DOCKETS
                                     if d not in STARTER_DOCKETS]
    elif args and args[0] == "--priority":
        dockets = MB_PRIORITY_DOCKETS
    else:
        dockets = args
    if not dockets:
        print(__doc__)
        sys.exit(1)
    failed = []
    for d in dockets:
        try:
            fetch_docket(d)
        except Exception as e:
            # one docket's transient failure must not kill the whole
            # sequential pass — record it, keep walking (D25/D26 resumable)
            print(f"FAIL {d}: {e}", file=sys.stderr)
            failed.append(d)
    if failed:
        print(f"failed dockets ({len(failed)}): {', '.join(failed)}", file=sys.stderr)
        sys.exit(2)

if __name__ == "__main__":
    main()
