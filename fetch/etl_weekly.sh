#!/bin/bash
# Weekly ETL: proceedings refresh + eCFR section sync + truth-spine reload.
set -u
export PYTHONUNBUFFERED=1   # D44: ETL logs must be observable mid-run
LOG=/mnt/data/_ECFS_/logs
mkdir -p "$LOG"
stamp=$(date -Is)
echo "=== weekly $stamp" >> "$LOG/etl-run.log"
fail() { echo "ETL-WEEKLY FAIL at $1: $2" >> "$LOG/etl-run.log"; exit 1; }

/home/eric/_ECFS_/venv/bin/python /home/eric/_ECFS_/fetch/fetch_proceedings.py \
  >> "$LOG/etl-proceedings-fetch.log" 2>&1 || fail proceedings "$?"
/home/eric/_ECFS_/venv/bin/python /home/eric/_ECFS_/load/load_proceedings.py \
  >> "$LOG/etl-load-proceedings.log" 2>&1 || fail load-proceedings "$?"
/home/eric/_ECFS_/venv/bin/python /home/eric/_ECFS_/fetch/fetch_ecfr.py \
  >> "$LOG/etl-ecfr-fetch.log" 2>&1 || fail ecfr "$?"
/home/eric/_ECFS_/venv/bin/python /home/eric/_ECFS_/load/load_truth_spine.py \
  >> "$LOG/etl-load-spine.log" 2>&1 || fail load-spine "$?"

echo "ETL WEEKLY OK $stamp" >> "$LOG/etl-run.log"
