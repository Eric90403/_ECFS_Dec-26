import sys, json, collections
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[2]))
from lib.normalize import normalize_name          # v1
from lib.entity_registry import norm as v3norm    # v3

names = set()
for line in open('/mnt/data/_ECFS_/raw/ecfs-filings/25-110/2026-12-07.jsonl'):
    r = json.loads(line)
    for fl in (r.get('filers') or []):
        nm = fl.get('name') if isinstance(fl, dict) else str(fl)
        if nm:
            names.add(nm)

k1, k3 = collections.defaultdict(set), collections.defaultdict(set)
for n in names:
    k1[normalize_name(n)].add(n)
    k3[v3norm(n)].add(n)

print(f"raw distinct filer strings in 25-110 : {len(names)}")
print(f"v1 normalize_name -> distinct keys   : {len(k1)}")
print(f"v3 norm           -> distinct keys   : {len(k3)}")
print(f"raw -> v1 collapsed {len(names)-len(k1)};  raw -> v3 collapsed {len(names)-len(k3)}")

print()
print("== clusters v1 MERGES that v3 does NOT ==")
n_found = 0
for k in sorted(k1):
    v1set = k1[k]
    if len(v1set) > 1 and len({v3norm(x) for x in v1set}) > 1:
        n_found += 1
        print(f"   v1 key: {k!r}")
        for x in sorted(v1set):
            print(f"        {x!r}  ->  v3: {v3norm(x)!r}")
print(f"   total: {n_found}")

print()
print("== the T-Mobile case (9 real variants, cross-docket) ==")
tm = ['T-Mobile','T-Mobile US','T-Mobile US, Inc.','T-Mobile USA','T-Mobile USA Inc.',
      'T-Mobile USA, Inc','T-Mobile USA, Inc.','T-Mobile USA,Inc.','T-Mobile, Inc.']
print(f"   raw variants: {len(tm)}")
print(f"   v1 distinct : {len({normalize_name(x) for x in tm})}  -> {sorted({normalize_name(x) for x in tm})}")
print(f"   v3 distinct : {len({v3norm(x) for x in tm})}  -> {sorted({v3norm(x) for x in tm})}")
