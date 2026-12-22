#!/bin/bash
# Daily radar digest runner (D81): invoked by ecfs-radar-daily.timer.
# Writes /mnt/data/_ECFS_/reports/radar-<UTC-date>.md (1-day lookback);
# logs to /mnt/data/_ECFS_/logs/radar-digest.log + radar-run.log.
# Exit code mirrors digest health (non-zero = API down or validation failed).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${ECFS_VENV:-$ROOT/venv}/bin/python"
export PATH="${ECFS_VENV:-$ROOT/venv}/bin:$PATH"
export PYTHONUNBUFFERED=1
LOG="${ECFS_LOG_ROOT:-/mnt/data/_ECFS_/logs}"
REPORTS="${ECFS_REPORT_ROOT:-/mnt/data/_ECFS_/reports}"
mkdir -p "$LOG" "$REPORTS"
stamp=$(date -u +%F)
cd "$ROOT" || exit 1
"$PYTHON" tools/radar_digest.py --days 1 --out "$REPORTS/radar-$stamp.md" \
  >> "$LOG/radar-digest.log" 2>&1
rc=$?
echo "$(date -Is) radar-$stamp.md rc=$rc" >> "$LOG/radar-run.log"
exit $rc
