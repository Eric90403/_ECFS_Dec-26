import json, glob, os, re, collections

SUFFIX = re.compile(r'\b(inc|llc|l\.l\.c|corp|corporation|co|company|ltd|limited|lp|llp|plc|sa|ag|gmbh|nv|bv|pte|usa|us|the)\b')
def norm(s):
    s = s.lower()
    s = re.sub(r'[^a-z0-9 ]+', ' ', s)
    s = SUFFIX.sub(' ', s)
    return re.sub(r'\s+', ' ', s).strip()

filers = collections.Counter()
lawfirms = collections.Counter()
per_docket = collections.defaultdict(set)

for d in sorted(glob.glob('/mnt/data/_ECFS_/raw/ecfs-filings/*/')):
    dk = os.path.basename(d.rstrip('/'))
    files = [f for f in sorted(glob.glob(d + '*.jsonl')) if os.path.getsize(f) > 0]
    if not files:
        continue
    for line in open(files[-1]):
        try:
            r = json.loads(line)
        except Exception:
            continue
        for fl in (r.get('filers') or []):
            nm = fl.get('name') if isinstance(fl, dict) else str(fl)
            if nm:
                filers[nm] += 1
                per_docket[dk].add(nm)
        for lf in (r.get('lawfirms') or []):
            nm = lf.get('name') if isinstance(lf, dict) else str(lf)
            if nm:
                lawfirms[nm] += 1

print(f"== dockets scanned: {len(per_docket)} | distinct filer strings: {len(filers)} ==")
print(f"== distinct lawfirm strings: {len(lawfirms)} ==")

print()
print("== near-duplicate filer clusters (same normalized key, >1 raw variant) ==")
groups = collections.defaultdict(set)
for nm in filers:
    groups[norm(nm)].add(nm)
dups = {k: v for k, v in groups.items() if len(v) > 1}
print(f"   {len(dups)} clusters cover {sum(len(v) for v in dups.values())} raw strings")
for k, v in sorted(dups.items(), key=lambda x: -len(x[1]))[:25]:
    print(f"     [{k}]")
    for nm in sorted(v):
        print(f"        {filers[nm]:>3}x  {nm!r}")

print()
print("== 25-110 filer strings (the docket under study) ==")
for nm in sorted(per_docket.get('25-110', [])):
    print("   ", repr(nm))

print()
print("== lawfirm strings (sample) ==")
for nm, c in lawfirms.most_common(20):
    print(f"    {c:>3}x  {nm!r}")

print()
print("== corporate-family collisions across dockets (heuristic: shared first token) ==")
first = collections.defaultdict(set)
for nm in filers:
    toks = norm(nm).split()
    if toks:
        first[toks[0]].add(nm)
for k, v in sorted(first.items(), key=lambda x: -len(x[1]))[:15]:
    if len(v) > 2:
        print(f"     {k!r}: {sorted(v)[:8]}")
