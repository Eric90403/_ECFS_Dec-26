#!/bin/bash
# Daily ETL runner (task 11): fetch + load in one pass, loud failures.
# Timers invoke this; each stage logs to /mnt/data/_ECFS_/logs/etl-<stage>.log
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${ECFS_VENV:-$ROOT/venv}/bin/python"
export PATH="${ECFS_VENV:-$ROOT/venv}/bin:$PATH"
export PYTHONUNBUFFERED=1   # D44: ETL logs must be observable mid-run
LOG="${ECFS_LOG_ROOT:-/mnt/data/_ECFS_/logs}"
mkdir -p "$LOG"
stamp=$(date -Is)
echo "=== $stamp" >> "$LOG/etl-run.log"

fail() { echo "ETL FAIL at $1: $2" >> "$LOG/etl-run.log"; systemctl --user list-timers >/dev/null 2>&1; exit 1; }

# 1. filings sync (watermark per docket; resumable). Exit codes: 2 = some
#    dockets failed their ladders — WARN and continue (D31 doctrine at the ETL
#    level: one bad docket must not skip the load+validate of everything else);
#    anything else = fatal.
"$PYTHON" "$ROOT/fetch/fetch_filings_docket.py" --starter \
  >> "$LOG/etl-filings-fetch.log" 2>&1
rc=$?
if [ "$rc" -eq 2 ]; then
  echo "WARN $stamp: filings fetch had per-docket failures (see etl-filings-fetch.log) — continuing" >> "$LOG/etl-run.log"
elif [ "$rc" -ne 0 ]; then
  fail filings-fetch "$rc"
fi

# 2. proceedings weekly handled by separate timer; daily: skip

# 3. FR sync (daily)
"$PYTHON" "$ROOT/fetch/fetch_fr.py" \
  >> "$LOG/etl-fr-fetch.log" 2>&1 || fail fr-fetch "$?"

# 4. load filings + express text into graph
"$PYTHON" "$ROOT/load/load_filings.py" \
  >> "$LOG/etl-load-filings.log" 2>&1 || fail load-filings "$?"

# 4b. FCC EDOCS Bureau RSS + trailing Daily Digest sync & offline Neo4j load (D91, Issue #16).
#     Exit code 2 = transient Akamai/rate-limit warnings — WARN and continue (D31 doctrine).
"$PYTHON" "$ROOT/fetch/fetch_edocs.py" --daily \
  >> "$LOG/etl-edocs-fetch.log" 2>&1
rc=$?
if [ "$rc" -eq 2 ]; then
  echo "WARN $stamp: edocs fetch had transient warnings (see etl-edocs-fetch.log) — continuing" >> "$LOG/etl-run.log"
elif [ "$rc" -ne 0 ]; then
  fail edocs-fetch "$rc"
fi

"$PYTHON" "$ROOT/load/load_edocs.py" \
  >> "$LOG/etl-load-edocs.log" 2>&1 || fail load-edocs "$?"

# 5. campaigns recompute — DISABLED (D38: express detail fetches are out of
#    scope; no new text_data arrives, so there is nothing to aggregate).
#    load/compute_campaigns.py remains as an on-demand tool for the
#    already-cached 14,332 express texts.

# 6. invariant validation (D34): graph must pass all checks before the run
#    is trusted; failures are loud in etl-validation.log AND the run log
"$PYTHON" "$ROOT/tools/validate_graph.py" \
  >> "$LOG/etl-validation.log" 2>&1 \
  || { echo "ETL VALIDATION FAILED $stamp" >> "$LOG/etl-run.log"; exit 1; }

echo "ETL OK $stamp" >> "$LOG/etl-run.log"
