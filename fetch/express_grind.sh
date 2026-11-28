#!/bin/bash
# 4-shard express text grind (idempotent; skips already-fetched ids)
set -u
for i in 0 1 2 3; do
  /home/eric/_ECFS_/venv/bin/python /home/eric/_ECFS_/fetch/fetch_express_text.py \
    --docket 02-278 --shard "$i" 4 >> "/mnt/data/_ECFS_/logs/express-shard-$i.log" 2>&1 &
done
wait
echo "express grind pass complete $(date -Is)"
