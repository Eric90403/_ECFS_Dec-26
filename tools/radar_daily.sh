#!/bin/bash
# Daily radar digest runner (D81): invoked by ecfs-radar-daily.timer.
# Writes /mnt/data/_ECFS_/reports/radar-<UTC-date>.md (1-day lookback);
# logs to /mnt/data/_ECFS_/logs/radar-digest.log + radar-run.log.
# Exit code mirrors digest health (non-zero = API down or validation failed).
set -u
export PATH=/home/eric/_ECFS_/venv/bin:$PATH
export PYTHONUNBUFFERED=1
LOG=/mnt/data/_ECFS_/logs
REPORTS=/mnt/data/_ECFS_/reports
mkdir -p "$LOG" "$REPORTS"
stamp=$(date -u +%F)
cd /home/eric/_ECFS_ || exit 1
venv/bin/python tools/radar_digest.py --days 1 --out "$REPORTS/radar-$stamp.md" \
  >> "$LOG/radar-digest.log" 2>&1
rc=$?
echo "$(date -Is) radar-$stamp.md rc=$rc" >> "$LOG/radar-run.log"
exit $rc
