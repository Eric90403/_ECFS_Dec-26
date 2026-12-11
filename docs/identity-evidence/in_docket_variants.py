import json, re, collections

SUFFIX = re.compile(r'\b(inc|llc|l\.l\.c|corp|corporation|co|company|ltd|limited|lp|llp|plc|the)\b')
def norm(s):
    s = s.lower()
    s = re.sub(r'[^a-z0-9 ]+', ' ', s)
    s = SUFFIX.sub(' ', s)
    return re.sub(r'\s+', ' ', s).strip()
def strip_acronym(s):
    return re.sub(r'\s*\([^)]*\)\s*$', '', s).strip()

names = set()
f = '/mnt/data/_ECFS_/raw/ecfs-filings/25-110/2026-12-07.jsonl'
for line in open(f):
    r = json.loads(line)
    for fl in (r.get('filers') or []):
        nm = fl.get('name') if isinstance(fl, dict) else str(fl)
        if nm:
            names.add(nm)

print("== 25-110: distinct filer strings ==", len(names))

g = collections.defaultdict(set)
for nm in names:
    g[norm(strip_acronym(nm))].add(nm)
dups = {k: v for k, v in g.items() if len(v) > 1}
print(f"== near-duplicate clusters WITHIN 25-110 (after stripping trailing acronym): {len(dups)} ==")
for k, v in sorted(dups.items()):
    print(f"   [{k}]")
    for nm in sorted(v):
        print(f"      {nm!r}")

print()
print("== how many 25-110 filer strings carry a trailing '(ACRONYM)'? ==")
ac = [n for n in names if re.search(r'\([A-Za-z0-9&/ ]+\)\s*$', n)]
print(f"   {len(ac)} of {len(names)}")
for n in sorted(ac)[:15]:
    print("     ", n)

print()
print("== person filers in 25-110 (individuals filing pro se?) ==")
persons = [n for n in names if len(n.split()) in (2, 3) and not re.search(r'(Inc|LLC|Corp|Association|Alliance|Group|Committee|Department|Coalition|Bureau|Company|Systems|Authority|Institute|Institute|University|City|County)', n)]
for n in sorted(persons):
    print("     ", repr(n))
