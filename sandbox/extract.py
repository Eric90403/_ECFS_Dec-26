"""Freewheel entity/relation extraction + a graph classifier/labeling agent.

Sandbox experiment: let the LLM discover the ontology of a filing, then have a
second LLM pass normalize labels against a seed dictionary. Nothing here writes
to Neo4j or mutates the pipeline; outputs are JSON files for inspection.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.llm import chat, parse_json  # noqa: E402

CHUNKS = Path("/mnt/data/_ECFS_/chunks/25-110/chunks.jsonl")
DICTIONARY = Path(__file__).resolve().parent / "dictionary.json"


# --------------------------------------------------------------------------- #
# inputs
# --------------------------------------------------------------------------- #
def load_dictionary() -> dict:
    return json.loads(DICTIONARY.read_text())


def load_chunks(sid: str) -> list[dict]:
    rows = []
    with CHUNKS.open() as fh:
        for line in fh:
            c = json.loads(line)
            if c.get("doc_id") == sid:
                rows.append(c)
    rows.sort(key=lambda c: c["id"])
    if not rows:
        raise SystemExit(f"no chunks for {sid} in {CHUNKS}")
    return rows


def document_blocks(chunks: list[dict]) -> str:
    out = []
    for c in chunks:
        out.append(
            f"[chunk_id={c['id']} page={c.get('page')} class={c.get('class')}]\n"
            f"{c['text']}"
        )
    return "\n\n".join(out)


# --------------------------------------------------------------------------- #
# prompts
# --------------------------------------------------------------------------- #
FREEWHEEL_SYSTEM = """You are an ontology-discovery agent for regulatory filings.
Read the document and produce a rich, evidence-grounded entity-relation graph.
You are NOT restricted to a predefined issue taxonomy. Infer the entities, entity
types, topics, claims, assumptions, and relations that the document actually
contains. Capture authorship and representation (who wrote or commissioned a
report, on whose behalf, and their roles), modelling assumptions and their
subjects, technologies, spectrum bands, metrics, standards, studies, legal
authorities, and the proceedings the document participates in. Every entity and
relation must be grounded in a verbatim quote with chunk_id and page. Return only
JSON."""

FREEWHEEL_USER = """Document record:
- filer: {filer}
- document_type: {dtype}
- date: {date}
- docket(s): {dockets}
- section: {section}

Document text (each block is one chunk; quote only exact contiguous text from a
single block):
{blocks}

Return JSON with exactly this shape:
{{
  "document": {{
    "title": "...",
    "document_type": "...",
    "date": "...",
    "summary": "2-4 sentence neutral summary",
    "filer_ids": ["e..."],
    "author_ids": ["e..."],
    "recipient_ids": ["e..."],
    "proceeding_ids": ["e..."]
  }},
  "entities": [
    {{
      "id": "e1",
      "name": "...",
      "type": "Organization|Person|Role|Document|Proceeding|Technology|SpectrumBand|Standard|Metric|Quantity|Method|Assumption|Claim|Recommendation|Topic|Event|LegalAuthority|Product|Dataset|Other",
      "subtype": "optional free label",
      "aliases": ["..."],
      "description": "one sentence",
      "claim_kind": "assumption|finding|prediction|comparison|definition|legal_argument|recommendation (only for claim-like entities)",
      "about_ids": ["e..."],
      "asserted_by_id": "e...",
      "challenges_ids": ["e..."],
      "topic_ids": ["e..."],
      "evidence": [{{"chunk_id": 0, "page": 0, "quote": "exact verbatim text"}}]
    }}
  ],
  "relations": [
    {{
      "id": "r1",
      "source": "e1",
      "relation": "AUTHORED",
      "target": "e2",
      "evidence": {{"chunk_id": 0, "page": 0, "quote": "exact verbatim text"}},
      "confidence": 0.0,
      "note": "optional"
    }}
  ]
}}

Entity types available (use these when they fit; you may propose new ones):
{entity_types}

Relation types available (use these when they fit; you may propose new ones):
{relation_types}

Rules:
1. Claims, assumptions, recommendations, findings, predictions, comparisons, and
   definitions are entities of type Claim, Assumption, or Recommendation with a
   `claim_kind`. Link them with `about_ids`, `asserted_by_id`, `challenges_ids`,
   `topic_ids`. Do NOT duplicate those links as relations.
2. Topics are entities of type Topic, in the document's own vocabulary (e.g.
   "building penetration", "coexistence", "adjacent channel interference").
   Do NOT map topics to FCC issue numbers.
3. Every entity needs at least one evidence item; every relation needs one. Use
   ONE short quote (<= 30 words) per entity/relation.
4. Quotes must be exact contiguous text from one chunk; include chunk_id and page.
5. Merge obvious aliases within this document, but do not invent identity.
6. Be thorough but compact: target {target_entities} entities and
   {target_relations} relations. Include every named organization, person,
   technology, band, metric, study, standard, and legal authority.
   Descriptions <= 15 words.
7. Do not include generic filler. Prefer specific, document-grounded nodes.
8. IDs: entities e1..eN; relations r1..rN. Use the exact IDs in references.
9. Capture modelling assumptions explicitly: the assumption, its subject, who
   asserted it, and who challenges it.
10. Output COMPACT JSON: no indentation, no pretty printing, no commentary. Keep
    it on as few lines as possible.
"""

NORMALIZE_SYSTEM = """You are a graph classifier and labeling agent.
You receive a freewheel entity-relation graph extracted from one filing and a
seed dictionary of entity types, relation types, and known entities. Normalize
the graph: merge aliases and duplicate mentions into canonical entities, map every
entity type and relation to the dictionary (or propose a new type/relation), and
dedupe relations while preserving provenance. Do not drop information. Return only
JSON."""

NORMALIZE_USER = """Seed dictionary:

ENTITY TYPES:
{entity_types}

RELATION TYPES:
{relation_types}

KNOWN ENTITIES (canonical anchors):
{known_entities}

Freewheel graph:
{graph}

Return JSON with exactly this shape:
{{
  "type_map": {{"RawType": {{"canonical": "Organization", "new": false, "reason": "..."}}}},
  "relation_map": {{"raw relation": {{"canonical": "AUTHORED", "new": false, "reason": "..."}}}},
  "canonical_entities": [
    {{
      "id": "E1",
      "name": "canonical name",
      "type": "Organization",
      "subtype": "...",
      "aliases": ["..."],
      "description": "...",
      "member_ids": ["e1", "e5"],
      "evidence_count": 2
    }}
  ],
  "canonical_relations": [
    {{
      "source": "E1",
      "relation": "AUTHORED",
      "target": "E2",
      "member_ids": ["r1", "r2"],
      "confidence": 0.9,
      "evidence": [{{"chunk_id": 0, "page": 0, "quote": "..."}}],
      "note": "optional"
    }}
  ],
  "new_types": [{{"name": "...", "description": "...", "examples": ["..."]}}],
  "new_relations": [{{"name": "...", "description": "...", "example": "..."}}],
  "notes": ["normalization decision worth surfacing"]
}}

Rules:
1. Merge only when clearly the same referent (aliases, abbreviations, spelling
   variants). Keep distinct when unsure.
2. Map to the closest dictionary type/relation. If none fits, propose a new one
   with a clear name and description.
3. Preserve `member_ids` so provenance is not lost.
4. Keep claim fields (claim_kind, about_ids, asserted_by_id, challenges_ids,
   topic_ids) on the canonical claim entities, remapped to canonical IDs.
5. Do not drop entities or relations. If two relations collapse, list both member
   ids and keep the union of evidence.
6. Canonical IDs: E1..EN for entities. Relations reference canonical IDs.
"""


# --------------------------------------------------------------------------- #
# LLM calls
# --------------------------------------------------------------------------- #
def _call_json(system: str, user: str, *, max_tokens: int, temperature: float,
               thinking: bool = False, reasoning_effort: str = "high",
               thinking_token_budget: int | None = None,
               required: tuple = ("entities",), attempts: int = 2,
               timeout: int = 1800):
    last = None
    for attempt in range(attempts):
        try:
            response = chat(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                max_tokens=max_tokens, temperature=temperature,
                thinking=thinking,
                reasoning_effort=(reasoning_effort
                                  if thinking and thinking_token_budget is None
                                  else None),
                thinking_token_budget=thinking_token_budget,
                timeout=timeout)
            obj = parse_json(response["content"])
            if not isinstance(obj, dict):
                raise ValueError("top-level JSON is not an object")
            if not any(isinstance(obj.get(k), list) and obj.get(k)
                       for k in required):
                raise ValueError(f"missing/non-empty required keys {required}")
            return obj, response
        except Exception as exc:  # noqa: BLE001
            last = exc
            # Ask for a more compact answer on retry.
            user = (user + "\n\nIMPORTANT: Your previous output was truncated or "
                    "invalid. Output COMPACT JSON only (no indentation). Keep one "
                    "short evidence quote per entity/relation and descriptions "
                    "under 15 words. Do not stop mid-JSON.")
    raise RuntimeError(f"LLM JSON call failed: {last}")


def freewheel_extract(chunks: list[dict], meta: dict, dictionary: dict,
                      *, temperature: float = 0.2, thinking: bool = False,
                      thinking_token_budget: int | None = None,
                      max_tokens: int = 60000, timeout: int = 1800):
    entity_types = "\n".join(
        f"- {t['name']}: {t['description']}"
        for t in dictionary["entity_types"])
    relation_types = "\n".join(
        f"- {r['name']}: {r['description']}"
        for r in dictionary["relation_types"])
    user = FREEWHEEL_USER.format(
        filer=meta.get("filer", ""), dtype=meta.get("type", ""),
        date=meta.get("date", ""), dockets=meta.get("dockets", ""),
        section=meta.get("section", ""),
        target_entities=meta.get("target_entities", "40-70"),
        target_relations=meta.get("target_relations", "60-120"),
        blocks=document_blocks(chunks), entity_types=entity_types,
        relation_types=relation_types)
    obj, response = _call_json(
        FREEWHEEL_SYSTEM, user, max_tokens=max_tokens, temperature=temperature,
        thinking=thinking, reasoning_effort="high",
        thinking_token_budget=thinking_token_budget,
        required=("entities",), timeout=timeout)
    return coerce_freewheel(obj), response


def normalize_graph(freewheel: dict, dictionary: dict, *,
                    thinking: bool = False,
                    thinking_token_budget: int | None = None,
                    max_tokens: int = 60000, timeout: int = 1800):
    entity_types = json.dumps(dictionary["entity_types"], indent=1)
    relation_types = json.dumps(dictionary["relation_types"], indent=1)
    known = json.dumps(dictionary.get("known_entities", []), indent=1)
    user = NORMALIZE_USER.format(
        entity_types=entity_types, relation_types=relation_types,
        known_entities=known, graph=json.dumps(freewheel, ensure_ascii=False))
    obj, response = _call_json(
        NORMALIZE_SYSTEM, user, max_tokens=max_tokens, temperature=0.0,
        thinking=thinking, reasoning_effort="high",
        thinking_token_budget=thinking_token_budget,
        required=("canonical_entities",), timeout=timeout)
    return coerce_normalized(obj, freewheel), response


# --------------------------------------------------------------------------- #
# coercion / repair
# --------------------------------------------------------------------------- #
def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _as_id_list(value):
    out = []
    for item in _as_list(value):
        if isinstance(item, dict):
            item = item.get("id") or item.get("entity_id")
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
    return list(dict.fromkeys(out))


def _evidence_list(value):
    out = []
    for ev in _as_list(value):
        if not isinstance(ev, dict):
            continue
        quote = (ev.get("quote") or "").strip()
        if not quote:
            continue
        out.append({"chunk_id": ev.get("chunk_id"), "page": ev.get("page"),
                    "quote": quote})
    return out


def coerce_freewheel(obj: dict) -> dict:
    if not isinstance(obj, dict):
        obj = {}
    entities = []
    seen = set()
    for i, ent in enumerate(_as_list(obj.get("entities"))):
        if not isinstance(ent, dict):
            continue
        eid = str(ent.get("id") or f"e{i + 1}").strip()
        if eid in seen:
            continue
        seen.add(eid)
        entities.append({
            "id": eid,
            "name": (ent.get("name") or "").strip(),
            "type": (ent.get("type") or "Other").strip(),
            "subtype": (ent.get("subtype") or "").strip(),
            "aliases": [str(a).strip() for a in _as_list(ent.get("aliases"))
                        if str(a).strip()],
            "description": (ent.get("description") or "").strip(),
            "claim_kind": (ent.get("claim_kind") or "").strip(),
            "about_ids": _as_id_list(ent.get("about_ids")),
            "asserted_by_id": (ent.get("asserted_by_id") or "").strip() or None,
            "challenges_ids": _as_id_list(ent.get("challenges_ids")),
            "topic_ids": _as_id_list(ent.get("topic_ids")),
            "evidence": _evidence_list(ent.get("evidence")),
        })
    ids = {e["id"] for e in entities}
    relations = []
    for i, rel in enumerate(_as_list(obj.get("relations"))):
        if not isinstance(rel, dict):
            continue
        source = str(rel.get("source") or "").strip()
        target = str(rel.get("target") or "").strip()
        if source not in ids or target not in ids:
            continue
        relations.append({
            "id": str(rel.get("id") or f"r{i + 1}").strip(),
            "source": source,
            "relation": (rel.get("relation") or "OTHER").strip(),
            "target": target,
            "evidence": _evidence_list([rel.get("evidence")]),
            "confidence": rel.get("confidence", 0.7),
            "note": (rel.get("note") or "").strip(),
        })
    doc = obj.get("document") if isinstance(obj.get("document"), dict) else {}
    document = {
        "title": (doc.get("title") or "").strip(),
        "document_type": (doc.get("document_type") or "").strip(),
        "date": (doc.get("date") or "").strip(),
        "summary": (doc.get("summary") or "").strip(),
        "filer_ids": _as_id_list(doc.get("filer_ids")),
        "author_ids": _as_id_list(doc.get("author_ids")),
        "recipient_ids": _as_id_list(doc.get("recipient_ids")),
        "proceeding_ids": _as_id_list(doc.get("proceeding_ids")),
    }
    return {"document": document, "entities": entities,
            "relations": relations}


def _norm_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def coerce_normalized(obj: dict, freewheel: dict) -> dict:
    if not isinstance(obj, dict):
        obj = {}
    raw_entities = {e["id"]: e for e in freewheel.get("entities", [])}
    raw_relations = freewheel.get("relations", [])

    canonical = []
    for i, ent in enumerate(_as_list(obj.get("canonical_entities"))):
        if not isinstance(ent, dict):
            continue
        cid = str(ent.get("id") or f"E{i + 1}").strip()
        canonical.append({
            "id": cid,
            "name": (ent.get("name") or "").strip(),
            "type": (ent.get("type") or "Other").strip(),
            "subtype": (ent.get("subtype") or "").strip(),
            "aliases": [str(a).strip() for a in _as_list(ent.get("aliases"))
                        if str(a).strip()],
            "description": (ent.get("description") or "").strip(),
            "member_ids": _as_id_list(ent.get("member_ids")),
            "claim_kind": (ent.get("claim_kind") or "").strip(),
            "about_ids": _as_id_list(ent.get("about_ids")),
            "asserted_by_id": (ent.get("asserted_by_id") or "").strip() or None,
            "challenges_ids": _as_id_list(ent.get("challenges_ids")),
            "topic_ids": _as_id_list(ent.get("topic_ids")),
            "evidence": _evidence_list(ent.get("evidence")),
        })

    # Fallback: one canonical entity per raw entity.
    if not canonical:
        for i, r in enumerate(freewheel.get("entities", [])):
            canonical.append({
                "id": f"E{i + 1}", "name": r.get("name", ""),
                "type": r.get("type", "Other"), "subtype": r.get("subtype", ""),
                "aliases": r.get("aliases", []), "description": r.get("description", ""),
                "member_ids": [r["id"]], "claim_kind": r.get("claim_kind", ""),
                "about_ids": r.get("about_ids", []),
                "asserted_by_id": r.get("asserted_by_id"),
                "challenges_ids": r.get("challenges_ids", []),
                "topic_ids": r.get("topic_ids", []), "evidence": r.get("evidence", []),
            })

    # --- deterministic reconciliation -------------------------------------
    # Build a name/alias -> canonical index, then let dictionary aliases win
    # over the LLM's member_ids. This fixes e.g. raw "FCC" being attached to
    # Wi-Fi Alliance instead of the FCC canonical entity.
    by_id = {c["id"]: c for c in canonical}
    key_to_canon = {}
    for c in canonical:
        for key in [c["name"]] + c["aliases"]:
            k = _norm_key(key)
            if k:
                key_to_canon.setdefault(k, c["id"])

    llm_membership = {}
    for c in canonical:
        for rid in c["member_ids"]:
            llm_membership.setdefault(rid, c["id"])

    used_ids = set(by_id)
    counter = 1
    def new_cid():
        nonlocal counter
        while f"E{counter}" in used_ids:
            counter += 1
        cid = f"E{counter}"
        used_ids.add(cid)
        counter += 1
        return cid

    raw_to_canon = {}
    for rid, r in raw_entities.items():
        best = None
        for key in [r.get("name", "")] + list(r.get("aliases") or []):
            k = _norm_key(key)
            if k in key_to_canon:
                best = key_to_canon[k]
                break
        if best is None:
            best = llm_membership.get(rid)
        if best is None:
            cid = new_cid()
            canonical.append({
                "id": cid, "name": r.get("name", ""),
                "type": r.get("type", "Other"), "subtype": r.get("subtype", ""),
                "aliases": list(r.get("aliases") or []),
                "description": r.get("description", ""),
                "member_ids": [rid], "claim_kind": r.get("claim_kind", ""),
                "about_ids": r.get("about_ids", []),
                "asserted_by_id": r.get("asserted_by_id"),
                "challenges_ids": r.get("challenges_ids", []),
                "topic_ids": r.get("topic_ids", []),
                "evidence": r.get("evidence", []),
            })
            by_id[cid] = canonical[-1]
            key_to_canon.setdefault(_norm_key(r.get("name", "")), cid)
            best = cid
        raw_to_canon[rid] = best

    # Rebuild membership from the reconciled mapping.
    members = defaultdict(list)
    for rid, cid in raw_to_canon.items():
        members[cid].append(rid)
    for c in canonical:
        if members.get(c["id"]):
            c["member_ids"] = members[c["id"]]

    # Aggregate claim fields / evidence from members (dictionary aliases may
    # have moved a mention to a different canonical entity).
    for c in canonical:
        about, asserted, challenges, topics = [], [], [], []
        evidence = list(c.get("evidence") or [])
        for m in c["member_ids"]:
            r = raw_entities.get(m)
            if not r:
                continue
            c["claim_kind"] = c.get("claim_kind") or r.get("claim_kind", "")
            about.extend(r.get("about_ids") or [])
            if r.get("asserted_by_id"):
                asserted.append(r["asserted_by_id"])
            challenges.extend(r.get("challenges_ids") or [])
            topics.extend(r.get("topic_ids") or [])
            evidence.extend(r.get("evidence") or [])
        seen = set()
        uniq_ev = []
        for ev in evidence:
            key = (ev.get("quote") or "").strip()
            if key and key not in seen:
                seen.add(key)
                uniq_ev.append(ev)
        c["about_ids"] = list(dict.fromkeys(about))
        c["asserted_by_id"] = asserted[0] if asserted else c.get("asserted_by_id")
        c["challenges_ids"] = list(dict.fromkeys(challenges))
        c["topic_ids"] = list(dict.fromkeys(topics))
        c["evidence"] = uniq_ev

    canon_ids = {e["id"] for e in canonical}
    for e in canonical:
        e["about_ids"] = list(dict.fromkeys(
            raw_to_canon.get(x, x) for x in e.get("about_ids") or []))
        e["challenges_ids"] = list(dict.fromkeys(
            raw_to_canon.get(x, x) for x in e.get("challenges_ids") or []))
        e["topic_ids"] = list(dict.fromkeys(
            raw_to_canon.get(x, x) for x in e.get("topic_ids") or []))
        if e.get("asserted_by_id"):
            e["asserted_by_id"] = raw_to_canon.get(
                e["asserted_by_id"], e["asserted_by_id"])
        e["about_ids"] = [x for x in e["about_ids"] if x in canon_ids]
        e["challenges_ids"] = [x for x in e["challenges_ids"] if x in canon_ids]
        e["topic_ids"] = [x for x in e["topic_ids"] if x in canon_ids]
        if e.get("asserted_by_id") not in canon_ids:
            e["asserted_by_id"] = None

    relations = []
    for i, rel in enumerate(_as_list(obj.get("canonical_relations"))):
        if not isinstance(rel, dict):
            continue
        src = raw_to_canon.get(str(rel.get("source")), str(rel.get("source")))
        tgt = raw_to_canon.get(str(rel.get("target")), str(rel.get("target")))
        if src not in canon_ids or tgt not in canon_ids or src == tgt:
            continue
        relations.append({
            "source": src,
            "relation": (rel.get("relation") or "OTHER").strip(),
            "target": tgt,
            "member_ids": _as_id_list(rel.get("member_ids")),
            "confidence": rel.get("confidence", 0.7),
            "evidence": _evidence_list(rel.get("evidence")),
            "note": (rel.get("note") or "").strip(),
        })

    if not relations:
        for rel in raw_relations:
            src = raw_to_canon.get(rel["source"])
            tgt = raw_to_canon.get(rel["target"])
            if src and tgt and src != tgt:
                relations.append({
                    "source": src, "relation": rel["relation"],
                    "target": tgt, "member_ids": [rel.get("id")],
                    "confidence": rel.get("confidence", 0.7),
                    "evidence": rel.get("evidence") or [],
                    "note": rel.get("note", ""),
                })

    return {
        "type_map": obj.get("type_map") or {},
        "relation_map": obj.get("relation_map") or {},
        "canonical_entities": canonical,
        "canonical_relations": relations,
        "new_types": _as_list(obj.get("new_types")),
        "new_relations": _as_list(obj.get("new_relations")),
        "notes": _as_list(obj.get("notes")),
    }
