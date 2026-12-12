"""Canonical entity registry + resolution agent for v3 filings.

Deterministic exact/alias match -> embedding candidate -> LLM adjudication ->
optional web verification. Unresolved mentions are preserved, never dropped.

SQLite is the shared registry so thousands of filings can be resolved
incrementally without re-embedding the world.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/home/eric/_ECFS_").resolve()
sys.path.insert(0, str(ROOT))

from lib.llm import embed  # noqa: E402
from lib.normalize import identity_key  # noqa: E402
from sandbox import extract  # noqa: E402

DB_DEFAULT = Path("/mnt/data/_ECFS_/gold_v3/entity_registry.sqlite")
NOW = datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm(value: str) -> str:
    s = (value or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")[:80]


def cos(a, b):
    d = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return d / (na * nb) if na and nb else 0.0


class EntityRegistry:
    def __init__(self, path: Path = DB_DEFAULT, *, threshold=0.88,
                 ambiguous=0.72, web=False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.threshold = threshold
        self.ambiguous = ambiguous
        self.web = web
        self._vec = None
        self._init()

    def _init(self):
        c = self.conn
        c.executescript("""
        CREATE TABLE IF NOT EXISTS canonical (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,
          subtype TEXT, aliases TEXT, description TEXT, source TEXT,
          confidence REAL, review_status TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS alias (
          alias_norm TEXT PRIMARY KEY, canonical_id TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mention (
          mention_id TEXT PRIMARY KEY, doc_id TEXT, local_id TEXT,
          name TEXT, type TEXT, context TEXT, canonical_id TEXT,
          confidence REAL, method TEXT, review_status TEXT, evidence TEXT,
          created_at TEXT);
        CREATE INDEX IF NOT EXISTS alias_cid ON alias(canonical_id);
        CREATE INDEX IF NOT EXISTS mention_doc ON mention(doc_id);
        """)
        c.commit()

    def rebuild_aliases(self, *, dry_run=False):
        """Rebuild the alias index from canonical.aliases using identity_key().

        The alias table is a derived index, so rebuilding is deterministic. Run
        this after any change to the normalization spec (v3 previously keyed
        aliases with its own weaker norm()).

        Returns (canonicals, keys, conflicts) where conflicts maps a key to the
        list of canonical ids claiming it — i.e. the duplicates the stricter key
        exposes. Conflicts are reported, never silently merged.
        """
        rows = self.conn.execute(
            "SELECT id, name, type, aliases FROM canonical ORDER BY id").fetchall()
        claims = defaultdict(list)
        for r in rows:
            names = [r["name"]] + (json.loads(r["aliases"] or "[]") or [])
            for a in names:
                k = identity_key(a, r["type"])
                if k and r["id"] not in claims[k]:
                    claims[k].append(r["id"])
        conflicts = {k: v for k, v in claims.items() if len(v) > 1}
        if not dry_run:
            self.conn.execute("DELETE FROM alias")
            self.conn.executemany(
                "INSERT OR REPLACE INTO alias(alias_norm, canonical_id) VALUES(?,?)",
                [(k, v[0]) for k, v in claims.items()])
            self.conn.commit()
        return len(rows), len(claims), conflicts

    # ---------- canonical ----------
    def _new_id(self, name, type):
        base = f"{(type or 'other').lower()}:{slug(name)}"
        cid = base
        n = 2
        while True:
            row = self.conn.execute(
                "SELECT id, name FROM canonical WHERE id=?", (cid,)).fetchone()
            if not row:
                return cid
            if norm(row["name"]) == norm(name):
                return cid
            cid = f"{base}-{n}"
            n += 1

    def upsert(self, name, type, *, subtype="", aliases=None, description="",
               source="llm", confidence=0.8, review_status="candidate",
               canonical_id=None):
        if canonical_id is None:
            row = self.conn.execute(
                "SELECT c.id AS id, c.type AS type FROM alias a "
                "JOIN canonical c ON a.canonical_id=c.id WHERE a.alias_norm=?",
                (identity_key(name, type),)).fetchone()
            if row and row["type"] == type:
                return row["id"]
            row = self.conn.execute(
                "SELECT id FROM canonical WHERE type=? AND lower(name)=lower(?)",
                (type, name)).fetchone()
            if row:
                return row["id"]
        cid = canonical_id or self._new_id(name, type)
        row = self.conn.execute("SELECT id FROM canonical WHERE id=?", (cid,)).fetchone()
        if row:
            return cid
        aliases = list(dict.fromkeys([name] + list(aliases or [])))
        self.conn.execute(
            "INSERT INTO canonical(id,name,type,subtype,aliases,description,source,"
            "confidence,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (cid, name, type or "Other", subtype or "", json.dumps(aliases),
             description or "", source, confidence, review_status, NOW))
        for a in aliases:
            k = identity_key(a, type)
            if not k:
                continue
            try:
                self.conn.execute("INSERT OR IGNORE INTO alias(alias_norm,canonical_id) "
                                  "VALUES(?,?)", (k, cid))
            except sqlite3.IntegrityError:
                pass
        self.conn.commit()
        if self._vec is not None:
            self._vec[cid] = embed([f"{name}. {type}. {' '.join(aliases)}"])[0]
        return cid

    def seed_known(self, known):
        for e in known:
            self.upsert(e["name"], e.get("type", "Other"),
                        subtype=e.get("subtype", ""),
                        aliases=e.get("aliases") or [],
                        source="dictionary", confidence=0.99,
                        review_status="asserted")

    def seed_documents(self):
        seeds = [
            ("National Telecommunications and Information Administration", "Organization", "GovernmentAgency", ["NTIA"]),
            ("U.S. Department of Transportation", "Organization", "GovernmentAgency", ["DOT", "Department of Transportation"]),
            ("Federal Communications Commission", "Organization", "GovernmentAgency", ["FCC", "Commission"]),
            ("Wi-Fi Alliance", "Organization", "TradeAssociation", ["WFA"]),
            ("Plum Consulting", "Organization", "ConsultingFirm", ["Plum"]),
            ("NextNav Inc.", "Organization", "Company", ["NextNav"]),
            ("GPS Innovation Alliance", "Organization", "TradeAssociation", ["GPSIA"]),
            ("Marlene H. Dortch", "Person", "", ["Marlene Dortch"]),
            ("Brendan Carr", "Person", "", ["Chairman Carr"]),
            ("Gabrielle Roth", "Person", "", ["Assistant Secretary Roth"]),
        ]
        for name, type, subtype, aliases in seeds:
            self.upsert(name, type, subtype=subtype, aliases=aliases,
                        source="document_metadata", confidence=0.99,
                        review_status="asserted")

    def _vectors(self):
        if self._vec is None:
            self._vec = {}
            rows = self.conn.execute(
                "SELECT id,name,type,aliases FROM canonical").fetchall()
            texts = [f"{r['name']}. {r['type']}. {r['aliases'] or ''}" for r in rows]
            if texts:
                vecs = []
                for i in range(0, len(texts), 32):
                    vecs.extend(embed(texts[i:i + 32]))
                for r, v in zip(rows, vecs):
                    self._vec[r["id"]] = v
        return self._vec

    def canonical(self, cid):
        r = self.conn.execute("SELECT * FROM canonical WHERE id=?", (cid,)).fetchone()
        return dict(r) if r else None

    def _canonical_tokens(self, cid):
        c = self.canonical(cid)
        if not c:
            return set()
        aliases = json.loads(c.get("aliases") or "[]")
        texts = [c.get("name", "")] + aliases
        return {t for s in texts for t in norm(s).split() if len(t) > 2}

    def _match_ok(self, mention_name, cid):
        mt = {t for t in norm(mention_name).split() if len(t) > 2}
        return bool(mt & self._canonical_tokens(cid))

    # ---------- mention resolution ----------
    def _record(self, m, cid, confidence, method, status):
        self.conn.execute(
            "INSERT OR REPLACE INTO mention(mention_id,doc_id,local_id,name,type,"
            "context,canonical_id,confidence,method,review_status,evidence,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (m["mention_id"], m.get("doc_id"), m.get("local_id"), m["name"],
             m.get("type"), m.get("context", ""), cid, confidence, method,
             status, json.dumps(m.get("evidence") or []), NOW))
        self.conn.commit()
        return {"mention_id": m["mention_id"], "canonical_id": cid,
                "confidence": round(confidence, 3), "method": method,
                "review_status": status}

    def resolve(self, mentions, *, doc_context=""):
        """Resolve mentions. Exact/alias -> embedding -> LLM; return rows."""
        self._vectors()
        out = []
        ambiguous = []
        for m in mentions:
            k = identity_key(m["name"], m.get("type"))
            if not k:
                out.append(self._record(m, None, 0.0, "empty", "unresolved"))
                continue
            r = self.conn.execute(
                "SELECT c.id AS id, c.type AS type FROM alias a "
                "JOIN canonical c ON a.canonical_id=c.id WHERE a.alias_norm=?",
                (k,)).fetchone()
            if r and (not m.get("type") or r["type"] == m.get("type")):
                out.append(self._record(m, r["id"], 1.0, "exact", "asserted"))
                continue
            v = embed([f"{m['name']}. {m.get('type','')}. {m.get('context','')}"])[0]
            same = [(cid, cos(v, cv)) for cid, cv in self._vec.items()
                    if (self.canonical(cid) or {}).get("type") == m.get("type")]
            pool = same or [(cid, cos(v, cv)) for cid, cv in self._vec.items()]
            pool.sort(key=lambda x: -x[1])
            if pool and pool[0][1] >= self.threshold:
                out.append(self._record(m, pool[0][0], pool[0][1], "embedding", "candidate"))
            else:
                ambiguous.append((m, v, pool[:5]))
        if ambiguous:
            resolved = []
            for i in range(0, len(ambiguous), 25):
                resolved.extend(self._llm_adjudicate(
                    ambiguous[i:i + 25], doc_context=doc_context))
            by_id = {x["mention_id"]: x for x in resolved}
            for m, _, _ in ambiguous:
                out.append(by_id.get(m["mention_id"]) or
                           self._record(m, None, 0.0, "llm", "unresolved"))
        return out

    def _llm_adjudicate(self, ambiguous, *, doc_context=""):
        lines = []
        for m, _, pool in ambiguous:
            cands = "; ".join(
                f"{cid} | {(self.canonical(cid) or {}).get('name')} "
                f"({(self.canonical(cid) or {}).get('type')})"
                for cid, _ in pool)
            lines.append(
                f"- {m['mention_id']} | {m['name']} | type={m.get('type')} | "
                f"context={m.get('context','')[:160]} | candidates: {cands or 'none'}")
        SYSTEM = ("You are an entity-resolution agent for FCC filings. Resolve mentions "
                  "to canonical entities. Return only JSON. Do not invent source URLs.")
        USER = f"""Document context: {doc_context}
Resolve each mention. Prefer a candidate of the same type. If none fits, propose a NEW
canonical entity. If the name is too generic or the type is uncertain, mark UNRESOLVED.
Do not invent a source URL; omit source_url unless you actually know an official URL.

Mentions:
{chr(10).join(lines)}

Return:
{{"mappings":[{{"mention_id":"...","action":"match|new|unresolved",
  "canonical_id":"...","canonical_name":"...","type":"...","aliases":["..."],
  "confidence":0.0,"reason":"...","source_url":"optional"}}]}}
"""
        obj, resp = extract._call_json(
            SYSTEM, USER, max_tokens=30000, temperature=0.0, thinking=True,
            thinking_token_budget=12000, timeout=1200, required=("mappings",))
        results = []
        for x in obj.get("mappings") or []:
            mid = x.get("mention_id")
            m = next((a[0] for a in ambiguous if a[0]["mention_id"] == mid), None)
            if not m:
                continue
            action = x.get("action")
            if action == "match" and x.get("canonical_id"):
                cid = x["canonical_id"]
                if cid and self.canonical(cid) and self._match_ok(m["name"], cid):
                    results.append(self._record(m, cid, x.get("confidence", 0.7),
                                                "llm", "candidate"))
                    continue
                # rejected match: try the mention's exact alias (it may have been
                # created earlier in this same batch), else create a guarded new one
                row = self.conn.execute(
                    "SELECT canonical_id FROM alias WHERE alias_norm=?",
                    (norm(m["name"]),)).fetchone()
                if row:
                    results.append(self._record(m, row["canonical_id"],
                                                x.get("confidence", 0.7), "llm_alias",
                                                "candidate"))
                    continue
                cid = self.upsert(
                    m["name"], m.get("type") or "Other", aliases=[],
                    description=m.get("context", ""), source="llm_guard",
                    confidence=0.5, review_status="needs_review")
                m = dict(m, evidence=(m.get("evidence") or []) + [{
                    "guard": "rejected_llm_match",
                    "rejected_canonical_id": x.get("canonical_id"),
                    "reason": x.get("reason", ""),
                }])
                results.append(self._record(m, cid, 0.5, "llm_new_guard",
                                            "needs_review"))
                continue
            if action == "new" and x.get("canonical_name"):
                vstatus, ver_ev, method = "candidate", [], "llm_new"
                if self.web and x.get("source_url"):
                    from lib.web_verify import verify
                    v = verify(x["canonical_name"],
                               x.get("type") or m.get("type") or "",
                               x["source_url"])
                    ver_ev = [{"source_url": x["source_url"], "verification": v}]
                    vstatus = "web_verified" if v.get("status") == "verified_web" else "needs_review"
                    method = "llm_new_web"
                cid = self.upsert(
                    x["canonical_name"], x.get("type") or m.get("type") or "Other",
                    aliases=x.get("aliases") or [], description=m.get("context", ""),
                    source=("web" if vstatus == "web_verified" else "llm"),
                    confidence=x.get("confidence", 0.6),
                    review_status=vstatus)
                m = dict(m, evidence=(m.get("evidence") or []) + ver_ev)
                results.append(self._record(m, cid, x.get("confidence", 0.6),
                                            method, vstatus))
                continue
            results.append(self._record(m, None, 0.0, "llm", "unresolved"))
        return results


if __name__ == "__main__":
    reg = EntityRegistry()
    reg.seed_known(json.loads((ROOT / "sandbox/dictionary.json").read_text())["known_entities"])
    reg.seed_documents()
    print("registry seeded:", reg.conn.execute("SELECT count(*) FROM canonical").fetchone()[0],
          "canonicals,", reg.conn.execute("SELECT count(*) FROM alias").fetchone()[0], "aliases")