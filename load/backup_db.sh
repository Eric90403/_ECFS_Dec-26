#!/bin/bash
# Neo4j backup dump -> /mnt/data/_ECFS_/backups/ (task 12). Keep last 14.
# Community edition has no online dump: stop DB briefly (03:30 window), dump, start.
set -u
JAVA_HOME=/mnt/data/_ECFS_/opt/jdk21
export JAVA_HOME
NEO4J_HOME=/mnt/data/_ECFS_/opt/neo4j
OUT=/mnt/data/_ECFS_/backups
mkdir -p "$OUT"
TS=$(date +%Y%m%d-%H%M%S)
PW=$(grep '^NEO4J_PASSWORD=' /home/eric/_ECFS_/.env | cut -d= -f2)
cypher() {
  curl -s -u "neo4j:$PW" -H "Content-Type: application/json" \
    -X POST http://127.0.0.1:7474/db/neo4j/tx/commit \
    -d "{\"statements\":[{\"statement\":\"$1\"}]}" >/dev/null
}
# Community edition: no STOP DATABASE, no online dump -> brief service stop
systemctl --user stop neo4j-ecfs.service
sleep 5
"$NEO4J_HOME/bin/neo4j-admin" database dump neo4j --to-path="$OUT" 2>&1 | tail -1
systemctl --user start neo4j-ecfs.service
# readiness poll: Community start takes >5s; a fixed sleep leaves callers
# hitting connection-refused on 7687 (2026-12-04 incident, D51)
for i in $(seq 1 60); do
  if curl -sf -o /dev/null http://127.0.0.1:7474/; then
    echo "neo4j ready (~$((i * 2))s)"
    break
  fi
  sleep 2
  if [ "$i" -eq 60 ]; then echo "BACKUP ABORT: neo4j not ready after 120s"; exit 1; fi
done
mv "$OUT/neo4j.dump" "$OUT/neo4j-$TS.dump" 2>/dev/null
ls -1t "$OUT"/neo4j-*.dump 2>/dev/null | tail -n +15 | xargs -r rm -f
ls -la "$OUT"/neo4j-$TS.dump 2>/dev/null || echo "BACKUP FAILED: no dump produced"
