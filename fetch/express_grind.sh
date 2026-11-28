#!/bin/bash
# Express text grind — SINGLE worker (D25 pacing after Akamai rate-limits).
# Sequential, resumable: re-run to continue where the pass stopped.
exec /home/eric/_ECFS_/venv/bin/python /home/eric/_ECFS_/fetch/fetch_express_text.py \
  --docket 02-278 >> /mnt/data/_ECFS_/logs/express-single.log 2>&1
