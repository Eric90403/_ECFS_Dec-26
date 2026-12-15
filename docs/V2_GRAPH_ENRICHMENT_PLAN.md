# V2 Graph Enrichment — Issue / Recommendation / Position / Argument Plan

**Status:** **IMPLEMENTED & SCALED (`D53`–`D83`, 2026-12-15).** Full V2 enrichment is live in Neo4j and Qdrant for **`WT 25-110`** (`38` Issues, `3,825` Positions, `9,077` Arguments, `1,698` Recommendations, `fcc_25_110_trx` = `7,875` pts), **`MB 26-263`** (`23` composite Petition+PN Issues, `325` Positions [`99.4%` valid], `608` Arguments, `132` Recommendations, `fcc_26_263_trx` = `473` pts), **`MB 25-168`** (`24` Issues, `365` Positions, `685` Arguments, `126` Recommendations, `fcc_25_168_trx` = `713` pts), **`SB 25-306`** (`35` map-reduce Issues, `1,894` Positions, `5,753` Arguments, `1,463` Recommendations, `fcc_25_306_trx` = `8,437` pts), and **`MB 25-322`** (`23` Issues, `471` Positions, `1,226` Arguments, `296` Recommendations, `fcc_25_322_trx` = `972` pts). Orchestrated end-to-end by `tools/run_docket_pipeline.py` using unified `/home/eric/_ECFS_/venv` (`qdrant-client` installed in `D80`; `/mnt/data/embed/venv` references below are historical). See `docs/CHECKPOINT.md` and `docs/ARCHITECTURE.md` for current operations.

**Update note (D82/D83, 2026-12-14/15):** `tools/extract_issues.py` now runs
full-coverage map-reduce for anchors `> 180k` chars (no silent truncation), the
orchestrator pauses `--auto` on incomplete issue-spine coverage, `lib/llm.py`
applies an 8-call/1s startup ramp, default `LLM_MODEL` is
`qwen4-35b-a3b-fp8-abliterated`, and all `*_trx` Qdrant collections were
re-embedded after fixing bidirectional attention in TRX50 `stella_server.py`
(see `docs/embedding.md` §3B).

**Operational note (D55):** active inference is TRX50-only
(`100.80.65.112:8003/8004`); ers76 has no embedder/reranker. The active
25-110 collection is `fcc_25_110_trx`. Historical local-service references
elsewhere in this plan are superseded by D54/D55.

**Schema note (D62, 2026-12-05):** the argument layer is QUOTE-FIRST as of
extract-v3 — `Argument = {arg_type, quote (verbatim sentence/line-bounded
span), page, chunk_id}`; there is NO `claim` and NO self-reported
`confidence`; `position.recommendation` is a quoted span object
{quote, page, chunk_id}, not prose. Claim/confidence references below are
historical (extract-v1/v2). Canonicalization clusters span embeddings
(stella recall + bge-reranker pair precision, within stance); summaries are
extractive quote mosaics.
**Date:** 2026-12-05
**Pilot:** WT Docket 25-110 (PNT). Scale targets (16-142, 24-240, corpus) are
explicitly OUT OF SCOPE until the Phase G gate passes.
**Supersedes/extends:** `docs/V2_TEXT_ENRICHMENT_SCOPE.md` §4 Phases 3–5 and
§5 schema. Phases 0–2 (ingest, text, chunk, index) are COMPLETE.

---

## Goal

Build a provenance-first extraction pipeline that turns the 25-110 filing
record into a Neo4j inventory of **issues, recommendations, positions
(support / oppose / mixed / conditional), and arguments** — every claim tied
to a filing, page, and verbatim quote — so the question *"What were the
issues, what recommendations were made, and who supported and opposed all of
them?"* is answered by a deterministic Cypher inventory, with vectors used
for candidate selection, canonicalization, and evidence drill-down.

---

## Research basis (citations)

1. **Edge et al., "From Local to Global: A GraphRAG Approach to
   Query-Focused Summarization," Microsoft Research, 2024.**
   [arXiv:2404.16130](https://arxiv.org/html/2404.16130). Vector RAG fails on
   *global sensemaking* questions whose answers are spread across a corpus;
   GraphRAG builds an LLM-extracted entity/relationship graph, partitions it
   into communities, pregenerates community summaries, and answers by
   map-reduce over those summaries. Our target query is a global-sensemaking
   query; per-issue summaries are our community-summary layer.
2. **Eidelman & Grom, "Argument Identification in Public Comments from
   eRulemaking," ICAIL '19.**
   [arXiv:1905.00572](https://arxiv.org/html/1905.00572v2). Directly on our
   domain. Findings we design around: (a) stance must be **per issue, not per
   document** — comments support some sections and oppose others; (b) the
   *why* matters more than the *what* — use an argument-claim taxonomy, not
   bare support/oppose; (c) hierarchical pipeline: argumentative-span
   detection → stance → claim type; (d) support classifies more easily than
   oppose (macro-F1 0.85 vs 0.65–0.70), so validate the oppose class harder.
3. **"RAG vs. GraphRAG: A Systematic Evaluation," 2025.**
   [arXiv:2502.11371](https://arxiv.org/pdf/2502.11371v1). GraphRAG is not
   universally better; local (entity + low-level community) retrieval often
   beats global-only. Supports a **router**, not a replacement.
4. **Neo4j, "RAG tutorial: How to build a RAG system on a knowledge graph"**
   and **"Hybrid Search in Neo4j"**
   ([neo4j.com/blog/developer/rag-tutorial/](https://neo4j.com/blog/developer/rag-tutorial/),
   [neo4j.com/blog/developer/hybrid-search-in-neo4j-full-text-vectors-and-graph-topology-with-cypher/](https://neo4j.com/blog/developer/hybrid-search-in-neo4j-full-text-vectors-and-graph-topology-with-cypher/)).
   Use Cypher for aggregation/exact answers, vectors for semantic entry
   points, graph traversal for connected context, and an agent/router to pick
   the tool per query. Log intermediate retrieval steps.
5. **"LLMs for Argument Mining," ALTA 2025.**
   [aclanthology.org/2025.alta-main.12.pdf](https://aclanthology.org/2025.alta-main.12.pdf).
   Decomposes LLM argument mining into detection, span extraction, and
   support/attack classification; reports false positives dominate Con
   (oppose) arguments — reinforces the oppose-class validation gate.

**Design consequence:** the graph is the *system of record for structured
claims*; vectors are the *system of discovery and evidence*. Do not attempt
to answer "any query" from the graph alone.

---

## Current context / assumptions (measured 2026-12-05)

- Repo: `/home/eric/_ECFS_` (git). Data: `/mnt/data/_ECFS_`.
- Graph: Neo4j 5.26 Community, `bolt://localhost:7687`, creds in
  `/home/eric/_ECFS_/.env` (`NEO4J_PASSWORD`). 391,822 Filings; 198,677
  Filers; 20,490 Proceedings. `tools/validate_graph.py` passes **8/8**.
- 25-110: 274 filings (270 standard + 4 express). Standard-only policy (D52).
- Text: `/mnt/data/_ECFS_/raw/ecfs-filing-text/25-110/<sid>/<n>_*.txt`
  (293 attachments, 267 sids; `{n}_` prefix is the attachment index).
  Manifest: `.../25-110/manifest.jsonl` (keys: `sid`, `n`, `file_name`,
  `filer_raw`, `type`, `date_received`, `status`, `text_chars`, `pages`,
  `bytes`, `ts`, `quarantine_reason`, optional `salvage`).
- Chunks: `/mnt/data/_ECFS_/chunks/25-110/chunks.jsonl` — **8,905** chunks,
  keys: `id, doc_id, docket, filer, type, date_received, class, para_no,
  chunk_i, page, breadcrumbs, self_cite, salvage, text`.
  `chunks_meta.jsonl` — 293 rows (one per attachment).
- Qdrant: `http://localhost:6333`, collection **`fcc_25_110_trx`**, 1024-dim
  Cosine, **8,879 points**, green. Payload keys: `doc_id, docket, filer,
  type, date_received, class, para_no, chunk_i, page, breadcrumbs,
  self_cite, salvage, n_footnotes, text`. Keyword indexes: `doc_id`,
  `docket`, `filer`, `type`, `class`, `salvage`, `date_received`. Integer
  indexes: `page`, `chunk_i`, `para_no`, `n_footnotes`.
- Embeddings: stella_en_1.5B_v5 at `http://100.80.65.112:8003/v1/embeddings`
  (TRX50 GPU; ers76 has no local inference service)
  (1024-dim). Query prefix (queries only): `S2P = "Instruct: Given a web
  search query, retrieve relevant passages that answer the query.\nQuery: "`.
- LLM: `qwen4-35b-a3b-fp8-abliterated` at `http://100.80.65.112:8009/v1`
  (OpenAI-compatible, 1M context). **Thinking ON by default**; reasoning is
  in a separate `reasoning` field; `content` is clean. Budget `max_tokens`
  for reasoning (16k+ for extraction).
- Venvs: `/home/eric/_ECFS_/venv/bin/python` (neo4j, dotenv, rapidfuzz,
  pytest; **no qdrant-client**). `/mnt/data/embed/venv/bin/python`
  (qdrant-client; use for anything importing qdrant).
- Tests: `venv/bin/python -m pytest tests/ -q` (baseline 38/38).
- Pre-commit hook (`.githooks/pre-commit`) **rejects code commits without a
  docs/ or NOTES.md change in the same commit**.
- Backup: `load/backup_db.sh` (stops Neo4j briefly; keep-last-14).
- Research API: `load/research_api.py`, systemd `ecfs-research.service`,
  `:8005`, read-only.
- Existing schema doc: `docs/DATA_MODEL.md`. Decision log: `NOTES.md`
  (D1–D52). Next decision id: **D53**.

### Conventions you must follow

- **D27:** text-mined data never assigns structural facts. Extraction may
  only create the enrichment edges defined below; it must never create or
  modify `FILED_IN`, `FILED_BY`, `REPRESENTED_BY`, `COMPRISES`,
  `IN_PROCEEDING`, `ESTABLISHED_BY`, or `AMENDED_BY`.
- **D24:** entity resolution is exact `norm_key` only; fuzzy matches go to
  REVIEW, never auto-merge.
- **Provenance:** every extracted node/edge carries `source_document`,
  `extractor`, `extractor_version`, `method`, `confidence`, `extracted_at`.
- **Text discipline:** source document text lives in Qdrant + raw disk. Do
  not put filing text in Neo4j. Short canonical labels and evidence quotes
  are allowed on nodes/edges (see Open Question Q3).
- **Idempotency:** every loader is MERGE-based; re-running must not change
  counts.
- **Backups:** run `load/backup_db.sh` before the first graph write in
  Phase E and before Phase G.

---

## Architecture / proposed approach

Top-down issue spine extracted from the Commission's own NOI (FCC-25-20A1)
plus bottom-up, per-filing extraction of positions/recommendations/arguments
from comments, replies, and ex partes. Vector retrieval (Qdrant) selects
candidate chunks per issue so LLM extraction is affordable; a strict JSON
contract + verbatim-quote validation keeps extraction grounded; embedding
canonicalization merges duplicate arguments/recommendations across filings;
Neo4j stores the typed, provenance-tagged graph; per-issue LLM summaries
provide the GraphRAG-style global layer; Cypher answers the inventory query
deterministically and vectors supply evidence drill-down.

```
NOI PDF ──pdftotext──> noi.txt ──LLM──> issues.json (issue spine)
                                          │
chunks.jsonl + Qdrant vectors ──candidate selection──┐
                                          ▼          ▼
                              LLM extraction (per filing, strict JSON)
                                          │
                              quote validation + repair retry
                                          ▼
                        data/extractions/25-110/<sid>.json
                                          │
                        embedding canonicalization (dedupe/merge)
                                          ▼
                 Neo4j (Issue/Recommendation/Argument/Position + provenance)
                                          │
                    per-issue summaries ──┤──> Qdrant summary collection
                                          ▼
                 Cypher inventory + research API + eval gate
```

---

## Data contracts

### Node labels and keys

| Label | Key | Properties |
|---|---|---|
| `Issue` | `issue_id` (e.g. `25-110:I03`) | `name`, `category`, `description`, `docket`, `source` (`noi_question`/`emergent`), `noi_para`, `summary_ref`, `summary_ts`, `summary_extractor` |
| `Recommendation` | `rec_id` (`rec:<sha1-16>`) | `text`, `issue_id`, `mention_count` |
| `Argument` | `arg_id` (`arg:<sha1-16>`) | `text`, `arg_type`, `issue_id`, `mention_count` |
| `Position` | `position_id` (`pos:<sha1-20>`) | `stance`, `confidence`, `page`, `quote`, `extractor`, `extractor_version`, `method`, `extracted_at` |

### Edges (all carry `source_document`, `extractor`, `extractor_version`,
`method`, `confidence`, `extracted_at` unless noted)

| Edge | From → To | Extra properties |
|---|---|---|
| `DISCUSSES` | Filing → Issue | `confidence` = vector similarity (candidate selection; no LLM) |
| `TAKES_POSITION` | Filing → Position | — |
| `ON_ISSUE` | Position → Issue | — |
| `RECOMMENDS` | Position → Recommendation | `page`, `quote` |
| `SUPPORTED_BY` | Position → Argument | `page`, `quote`, `arg_type` |

### Stance and argument taxonomies

`STANCES = support, oppose, mixed, conditional, neutral, unclear`.
`ARG_TYPES` (Eidelman & Grom 2019 + FCC-technical): `burdensome`,
`overreach`, `lacks_clarity`, `too_broad`, `too_narrow`,
`disputed_information`, `legal_challenge`, `seeks_exclusion`,
`requests_clarification`, `conflicting_interests`, `not_sufficient_time`,
`technical_feasibility`, `interference`, `economic_impact`,
`public_safety`, `national_security`, `foreign_dependence`, `resilience`,
`other`.

### Per-filing extraction JSON (`data/extractions/25-110/<sid>.json`)

```json
{
  "submission_id": "10428203750336",
  "docket": "25-110",
  "extractor": "qwen4-35b-a3b-fp8-abliterated",
  "extractor_version": "extract-v1",
  "extracted_at": "2026-12-05T00:00:00Z",
  "candidates": [{"issue_id": "25-110:I03", "chunk_id": 1234, "score": 0.71}],
  "positions": [
    {
      "issue_id": "25-110:I03",
      "stance": "oppose",
      "recommendation": "Reject the proposed Lower 900 MHz band swap.",
      "arguments": [
        {"arg_type": "interference",
         "claim": "The swap would cause harmful interference to tolling systems.",
         "quote": "unacceptable interference to incumbent tolling operations",
         "page": 7, "chunk_id": 1234}
      ],
      "quotes": [{"quote": "unacceptable interference", "page": 7, "chunk_id": 1234}],
      "confidence": 0.86
    }
  ],
  "validation_errors": []
}
```

---

## Implementation tasks

**TDD rule for every code task:** write the test → run it and watch it fail →
implement minimally → run it and watch it pass → commit. Commands assume
`cd /home/eric/_ECFS_`. The pre-commit hook requires a docs/ or NOTES.md
change in every code commit; each commit below includes one.

### Phase A — Foundations (pure, offline)

#### A1. Config constants

**Files:** `lib/config.py`, `tests/test_config_enrichment.py`

Append to `lib/config.py`:

```python
# --- V2 graph enrichment (D53) ---
ENRICH_ROOT = DATA_ROOT / "enrichment"
GOLD_ROOT = DATA_ROOT / "gold"
LLM_URL = os.environ.get("ECFS_LLM_URL", "http://100.80.65.112:8009/v1/chat/completions")
LLM_MODEL = os.environ.get("ECFS_LLM_MODEL", "qwen4-35b-a3b-fp8-abliterated")
EMBED_URL = os.environ.get("ECFS_EMBED_URL", "http://100.80.65.112:8003/v1/embeddings")
EMBED_MODEL = os.environ.get("ECFS_EMBED_MODEL", "dunzhang/stella_en_1.5B_v5")
QDRANT_URL = os.environ.get("ECFS_QDRANT_URL", "http://localhost:6333")

def docket_collection(docket: str) -> str:
    return "fcc_" + docket.replace("-", "_").replace(".", "_")
```

`tests/test_config_enrichment.py`:

```python
from lib import config

def test_enrichment_paths():
    assert config.ENRICH_ROOT.name == "enrichment"
    assert config.GOLD_ROOT.name == "gold"
    assert config.docket_collection("25-110") == "fcc_25_110_trx"
    assert config.LLM_MODEL == "qwen4-35b-a3b-fp8-abliterated"
```

Run: `venv/bin/python -m pytest tests/test_config_enrichment.py -q` → `1 passed`.
Commit: `V2 enrichment: config constants (D53)` + NOTES.md stub.

#### A2. Extraction schema + validation

**Files:** `lib/extract_schema.py`, `tests/test_extract_schema.py`

`lib/extract_schema.py`:

```python
"""Extraction schema + validation for V2 graph enrichment (pure, no I/O).

Taxonomy grounded in Eidelman & Grom (ICAIL 2019) argument-claim types for
eRulemaking comments, extended with FCC-technical categories.
"""
from __future__ import annotations

STANCES = ("support", "oppose", "mixed", "conditional", "neutral", "unclear")
ARG_TYPES = (
    "burdensome", "overreach", "lacks_clarity", "too_broad", "too_narrow",
    "disputed_information", "legal_challenge", "seeks_exclusion",
    "requests_clarification", "conflicting_interests", "not_sufficient_time",
    "technical_feasibility", "interference", "economic_impact",
    "public_safety", "national_security", "foreign_dependence",
    "resilience", "other",
)
EXTRACTOR_VERSION = "extract-v1"

def norm_ws(s: str) -> str:
    return " ".join((s or "").split())

def quote_in_source(quote: str, source_text: str) -> bool:
    q = norm_ws(quote)
    return bool(q) and q in norm_ws(source_text)

def validate_position(p: dict, issue_ids: set, source_text: str) -> list:
    errs = []
    if p.get("issue_id") not in issue_ids:
        errs.append(f"unknown issue_id {p.get('issue_id')!r}")
    if p.get("stance") not in STANCES:
        errs.append(f"bad stance {p.get('stance')!r}")
    rec = p.get("recommendation")
    if rec is not None and (not isinstance(rec, str) or not rec.strip()):
        errs.append("recommendation must be non-empty string or null")
    args = p.get("arguments")
    if not isinstance(args, list):
        errs.append("arguments must be a list")
        args = []
    for j, a in enumerate(args):
        if a.get("arg_type") not in ARG_TYPES:
            errs.append(f"argument[{j}] bad arg_type {a.get('arg_type')!r}")
        if not (a.get("claim") or "").strip():
            errs.append(f"argument[{j}] empty claim")
        if not (a.get("quote") or "").strip():
            errs.append(f"argument[{j}] empty quote")
        elif not quote_in_source(a["quote"], source_text):
            errs.append(f"argument[{j}] quote not in source")
        if not isinstance(a.get("page"), int):
            errs.append(f"argument[{j}] page must be int")
    conf = p.get("confidence")
    if not isinstance(conf, (int, float)) or not (0 <= conf <= 1):
        errs.append("confidence must be 0..1")
    return errs

def validate_extraction(obj: dict, issue_ids: set, source_text: str) -> list:
    if not isinstance(obj, dict):
        return ["extraction is not an object"]
    errs = []
    if not obj.get("submission_id"):
        errs.append("missing submission_id")
    positions = obj.get("positions")
    if not isinstance(positions, list):
        return errs + ["positions is not a list"]
    for i, p in enumerate(positions):
        errs.extend(f"positions[{i}]: {e}"
                    for e in validate_position(p, issue_ids, source_text))
    return errs
```

`tests/test_extract_schema.py`:

```python
from lib.extract_schema import (quote_in_source, validate_position,
                                validate_extraction, STANCES, ARG_TYPES)

SRC = "The swap would cause harmful interference to incumbent tolling operations."

def _p(**over):
    p = {"issue_id": "25-110:I01", "stance": "oppose",
         "recommendation": "Reject the swap.",
         "arguments": [{"arg_type": "interference",
                       "claim": "It interferes.",
                       "quote": "harmful interference", "page": 7}],
         "confidence": 0.9}
    p.update(over)
    return p

def test_quote_normalization():
    assert quote_in_source("  harmful   interference ", SRC)
    assert not quote_in_source("no such text", SRC)

def test_valid_position():
    assert validate_position(_p(), {"25-110:I01"}, SRC) == []

def test_bad_stance_and_issue():
    errs = validate_position(_p(stance="maybe", issue_id="X"), {"25-110:I01"}, SRC)
    assert any("stance" in e for e in errs)
    assert any("issue_id" in e for e in errs)

def test_quote_must_be_verbatim():
    p = _p(arguments=[{"arg_type": "interference", "claim": "c",
                       "quote": "paraphrased claim", "page": 1}])
    assert any("not in source" in e for e in validate_position(p, {"25-110:I01"}, SRC))

def test_extraction_shape():
    obj = {"submission_id": "S1", "positions": [_p()]}
    assert validate_extraction(obj, {"25-110:I01"}, SRC) == []
    assert validate_extraction({"positions": {}}, {"25-110:I01"}, SRC)
```

Run: `venv/bin/python -m pytest tests/test_extract_schema.py -q` → `5 passed`.
Commit: `V2 enrichment: extraction schema + validation (D53)`.

#### A3. LLM/embedding client with tolerant JSON parsing

**Files:** `lib/llm.py`, `tests/test_llm.py`

`lib/llm.py`:

```python
"""OpenAI-compatible clients for the V2 pipeline (LLM :8009, TRX50 embed :8003)."""
from __future__ import annotations
import json, time, urllib.error, urllib.request
from lib import config

def chat(messages, *, max_tokens=8192, temperature=0.0, thinking=True,
         timeout=600, attempts=4):
    body = {"model": config.LLM_MODEL, "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature}
    if not thinking:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    data = json.dumps(body).encode()
    last = None
    for a in range(attempts):
        try:
            req = urllib.request.Request(
                config.LLM_URL, data=data,
                headers={"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=timeout))
            msg = r["choices"][0]["message"]
            return {"content": msg.get("content") or "",
                    "reasoning": msg.get("reasoning") or "",
                    "usage": r.get("usage", {})}
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}"
        except Exception as e:
            last = str(e)
        time.sleep(5 * (a + 1))
    raise RuntimeError(f"chat failed after {attempts}: {last}")

def embed(texts, *, timeout=300, attempts=6):
    body = json.dumps({"model": config.EMBED_MODEL, "input": texts}).encode()
    last = None
    for a in range(attempts):
        try:
            req = urllib.request.Request(
                config.EMBED_URL, data=body,
                headers={"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=timeout))
            return [d["embedding"] for d in sorted(r["data"], key=lambda x: x["index"])]
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}"
        except Exception as e:
            last = str(e)
        time.sleep(10 * (a + 1))
    raise RuntimeError(f"embed failed after {attempts}: {last}")

def parse_json(content: str):
    """Tolerant JSON extraction: plain, fenced, or embedded in prose."""
    s = (content or "").strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        if s.endswith("```"):
            s = s.rsplit("```", 1)[0]
        s = s.strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        i = s.find(opener)
        if i < 0:
            continue
        depth = 0
        for j in range(i, len(s)):
            if s[j] == opener:
                depth += 1
            elif s[j] == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(s[i:j + 1])
                    except Exception:
                        break
    raise ValueError(f"no JSON in content: {content[:200]!r}")
```

`tests/test_llm.py`:

```python
import pytest
from lib.llm import parse_json

def test_plain():
    assert parse_json('{"a": 1}') == {"a": 1}

def test_fenced():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}

def test_prose_wrapped():
    assert parse_json('Here you go:\n{"a": [1,2]}\nDone.') == {"a": [1, 2]}

def test_array():
    assert parse_json('[1,2,3]') == [1, 2, 3]

def test_garbage_raises():
    with pytest.raises(ValueError):
        parse_json('no json at all')
```

Run: `venv/bin/python -m pytest tests/test_llm.py -q` → `5 passed`.
Commit: `V2 enrichment: LLM client + tolerant JSON parser (D53)`.

#### A4. Candidate selection (pure)

**Files:** `lib/candidates.py`, `tests/test_candidates.py`

`lib/candidates.py`:

```python
"""Candidate chunk selection for extraction (pure, no I/O)."""
from __future__ import annotations
import math

def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0

def top_k(query_vec, chunks, k):
    """chunks: [{id, vector, page, text}] -> top-k by cosine, descending."""
    return sorted(chunks, key=lambda c: cosine(query_vec, c["vector"]),
                  reverse=True)[:k]

def merge_candidates(per_issue, cap):
    """per_issue: {issue_id: [chunk,...]} -> deduped list, capped."""
    seen = {}
    for chunks in per_issue.values():
        for c in chunks:
            seen.setdefault(c["id"], c)
    return list(seen.values())[:cap]
```

`tests/test_candidates.py`:

```python
from lib.candidates import cosine, top_k, merge_candidates

def test_cosine():
    assert abs(cosine([1, 0], [1, 0]) - 1.0) < 1e-9
    assert abs(cosine([1, 0], [0, 1])) < 1e-9

def test_top_k_orders_by_similarity():
    chunks = [{"id": 1, "vector": [1, 0]}, {"id": 2, "vector": [0.9, 0.1]},
              {"id": 3, "vector": [0, 1]}]
    assert [c["id"] for c in top_k([1, 0], chunks, 2)] == [1, 2]

def test_merge_dedupes_and_caps():
    per = {"A": [{"id": 1}, {"id": 2}], "B": [{"id": 2}, {"id": 3}]}
    assert [c["id"] for c in merge_candidates(per, 10)] == [1, 2, 3]
    assert len(merge_candidates(per, 2)) == 2
```

Run: `venv/bin/python -m pytest tests/test_candidates.py -q` → `3 passed`.
Commit: `V2 enrichment: candidate selection (D53)`.

#### A5. Greedy clustering (pure)

**Files:** `lib/cluster.py`, `tests/test_cluster.py`

`lib/cluster.py`:

```python
"""Greedy cosine clustering for canonicalization (pure, no I/O)."""
from __future__ import annotations
from lib.candidates import cosine

def greedy_clusters(ids, vectors, threshold=0.92):
    """ids[i] <-> vectors[i]. Returns list of clusters (lists of ids)."""
    clusters = []  # {"members": [id], "centroid": vec}
    for i, v in zip(ids, vectors):
        best, best_sim = None, -1.0
        for ci, c in enumerate(clusters):
            sim = cosine(v, c["centroid"])
            if sim > best_sim:
                best, best_sim = ci, sim
        if best is not None and best_sim >= threshold:
            cl = clusters[best]
            cl["members"].append(i)
            n = len(cl["members"])
            cl["centroid"] = [(cl["centroid"][d] * (n - 1) + v[d]) / n
                              for d in range(len(v))]
        else:
            clusters.append({"members": [i], "centroid": list(v)})
    return [c["members"] for c in clusters]

def medoid(ids, vectors):
    """Return the id with highest mean cosine to the others."""
    if len(ids) == 1:
        return ids[0]
    best, best_score = ids[0], -1.0
    for i, v in zip(ids, vectors):
        s = sum(cosine(v, w) for w in vectors) / len(vectors)
        if s > best_score:
            best, best_score = i, s
    return best
```

`tests/test_cluster.py`:

```python
from lib.cluster import greedy_clusters, medoid

def test_clusters_near_duplicates():
    ids = ["a", "b", "c"]
    vecs = [[1, 0], [0.99, 0.01], [0, 1]]
    clusters = greedy_clusters(ids, vecs, threshold=0.92)
    assert sorted(sorted(c) for c in clusters) == [["a", "b"], ["c"]]

def test_medoid_picks_central():
    ids = ["a", "b"]
    vecs = [[1, 0], [0.9, 0.1]]
    assert medoid(ids, vecs) in ids
```

Run: `venv/bin/python -m pytest tests/test_cluster.py -q` → `2 passed`.
Commit: `V2 enrichment: greedy clustering (D53)`.

---

### Phase B — Top-down issue spine

#### B1. Issue extraction from the NOI

**Files:** `tools/extract_issues.py`, `tests/test_extract_issues.py`

`tools/extract_issues.py`:

```python
#!/usr/bin/env python3
"""Extract the issue/question ontology from the NOI (top-down issue spine)."""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import chat, parse_json
from lib.extract_schema import norm_ws, quote_in_source

CATEGORIES = ("spectrum", "technology", "interference", "resilience",
              "timing", "economic", "legal", "public_safety",
              "national_security", "other")
NOI_PDF = config.RAW_ROOT / "probe/2026-12-04-v2-discovery/FCC-25-20A1_NOI.pdf"

PROMPT = """You are extracting the issue/question ontology from an FCC Notice of Inquiry.
Return ONLY JSON: {{"issues":[{{"name":"...","category":"...","noi_para":N,"description":"...","quote":"..."}}]}}
Rules:
- One issue per distinct question/topic the NOI asks about.
- category one of: {cats}.
- noi_para = paragraph number where the issue appears (integer).
- quote = verbatim sentence(s) from the NOI stating the issue.
NOI text:
{text}
"""

def build_issues(raw, source_text, docket):
    """Pure: validate LLM output, assign issue_ids, return (issues, errors)."""
    issues, errs = [], []
    for n, r in enumerate(raw.get("issues", []), 1):
        iid = f"{docket}:I{n:02d}"
        if not (r.get("name") or "").strip():
            errs.append(f"{iid}: missing name")
            continue
        if r.get("category") not in CATEGORIES:
            errs.append(f"{iid}: bad category {r.get('category')!r}")
        if not isinstance(r.get("noi_para"), int):
            errs.append(f"{iid}: noi_para must be int")
        if not quote_in_source(r.get("quote", ""), source_text):
            errs.append(f"{iid}: quote not in NOI")
        issues.append({
            "issue_id": iid,
            "name": r["name"].strip(),
            "category": r.get("category", "other"),
            "noi_para": r.get("noi_para"),
            "description": (r.get("description") or "").strip(),
            "quote": norm_ws(r.get("quote", "")),
            "docket": docket,
            "source": "noi_question",
        })
    return issues, errs

def main():
    docket = sys.argv[1] if len(sys.argv) > 1 else "25-110"
    out = config.ENRICH_ROOT / docket
    out.mkdir(parents=True, exist_ok=True)
    txt = out / "noi.txt"
    if not txt.exists():
        subprocess.run(["pdftotext", "-layout", str(NOI_PDF), str(txt)], check=True)
    source = txt.read_text(errors="replace")
    resp = chat([
        {"role": "system", "content": "You extract structured regulatory ontologies."},
        {"role": "user", "content": PROMPT.format(
            cats=", ".join(CATEGORIES), text=source)}],
        max_tokens=16384, thinking=True)
    raw = parse_json(resp["content"])
    issues, errs = build_issues(raw, source, docket)
    (out / "issues.json").write_text(json.dumps(issues, indent=1))
    with (out / "issue_spans.jsonl").open("w") as fh:
        for i in issues:
            fh.write(json.dumps({"issue_id": i["issue_id"],
                                 "noi_para": i["noi_para"],
                                 "quote": i["quote"]}) + "\n")
    print(f"issues: {len(issues)} | warnings: {len(errs)}")
    for e in errs[:20]:
        print("  WARN", e)
    return 1 if not issues else 0

if __name__ == "__main__":
    raise SystemExit(main())
```

`tests/test_extract_issues.py`:

```python
from tools.extract_issues import build_issues

SRC = "12. We seek comment on the Lower 900 MHz band plan. Should we reconfigure it?"

def test_build_issues_assigns_ids_and_validates_quotes():
    raw = {"issues": [{"name": "Lower 900 MHz band plan", "category": "spectrum",
                       "noi_para": 12, "description": "band plan",
                       "quote": "We seek comment on the Lower 900 MHz band plan."}]}
    issues, errs = build_issues(raw, SRC, "25-110")
    assert issues[0]["issue_id"] == "25-110:I01"
    assert issues[0]["source"] == "noi_question"
    assert errs == []

def test_build_issues_flags_bad_quote_and_category():
    raw = {"issues": [{"name": "X", "category": "nope", "noi_para": 1,
                       "quote": "not in source"}]}
    _, errs = build_issues(raw, SRC, "25-110")
    assert any("category" in e for e in errs)
    assert any("quote" in e for e in errs)
```

Run: `venv/bin/python -m pytest tests/test_extract_issues.py -q` → `2 passed`.
Then run the real extraction:
`venv/bin/python tools/extract_issues.py 25-110` → prints `issues: N | warnings: M`.
Verify: `python -c "import json; d=json.load(open('/mnt/data/_ECFS_/enrichment/25-110/issues.json')); print(len(d), d[0]['name'])"`.
**Owner gate:** review `issues.json`; edit names/categories/merge duplicates by
hand if needed (this file is the ontology; everything downstream keys off it).
Commit: `V2 enrichment: NOI issue spine (D53)` + issues.json + NOTES.md.

---

### Phase C — Bottom-up position extraction

#### C1. Extraction contract + prompt + state (pure parts)

**Files:** `tools/extract_positions.py`, `tests/test_extract_positions.py`

`tools/extract_positions.py` (part 1 — pure functions):

```python
#!/usr/bin/env python3
"""Extract per-filing positions/recommendations/arguments on the issue spine.

Resumable. Candidate chunks are selected by vector similarity (Qdrant) per
issue; the LLM extracts strict JSON; every quote is validated against the
candidate text. Run with the embed venv (qdrant-client):
    /mnt/data/embed/venv/bin/python tools/extract_positions.py 25-110 --limit 20
"""
from __future__ import annotations
import json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import chat, parse_json, embed
from lib.extract_schema import (ARG_TYPES, EXTRACTOR_VERSION, norm_ws,
                                validate_extraction)
from lib.candidates import top_k, merge_candidates

S2P = ("Instruct: Given a web search query, retrieve relevant passages that "
       "answer the query.\nQuery: ")
EXTRACT_PROMPT = """You are extracting structured positions from an FCC filing.
Issues (id: name — description):
{issues}

Filing excerpts (each has chunk_id and page):
{chunks}

Return ONLY JSON:
{{"positions":[{{"issue_id":"...","stance":"support|oppose|mixed|conditional|neutral|unclear","recommendation":"... or null","arguments":[{{"arg_type":"...","claim":"...","quote":"...","page":N,"chunk_id":N}}],"quotes":[{{"quote":"...","page":N,"chunk_id":N}}],"confidence":0.0}}]}}
Rules:
- Only include issues the filing actually addresses.
- stance is the filing's stance toward the issue.
- recommendation = the specific action the filing asks the FCC to take, or null.
- arguments: claim = the reason; quote = verbatim text from the excerpts;
  page/chunk_id must match the excerpt.
- arg_type one of: {arg_types}.
- confidence 0..1.
"""

def build_prompt(issues, candidates):
    issue_block = "\n".join(
        f"- {i['issue_id']}: {i['name']} — {i.get('description','')}"
        for i in issues)
    chunk_block = "\n\n".join(
        f"[chunk_id={c['id']} page={c['page']}]\n{c['text']}" for c in candidates)
    return EXTRACT_PROMPT.format(issues=issue_block, chunks=chunk_block,
                                 arg_types=", ".join(ARG_TYPES))

def build_extraction(obj, sid, docket, candidates, issue_ids):
    """Pure: attach metadata + validate. Returns (extraction, errors)."""
    source = "\n".join(c["text"] for c in candidates)
    obj = dict(obj)
    obj["submission_id"] = sid
    obj["docket"] = docket
    obj["extractor"] = config.LLM_MODEL
    obj["extractor_version"] = EXTRACTOR_VERSION
    obj["extracted_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    errs = validate_extraction(obj, issue_ids, source)
    obj["validation_errors"] = errs
    return obj, errs

def load_state(path):
    if not path.exists():
        return {"done": []}
    return json.loads(path.read_text())

def save_state(path, state):
    path.write_text(json.dumps(state))
```

`tests/test_extract_positions.py`:

```python
import json
from tools.extract_positions import build_prompt, build_extraction, load_state, save_state

ISSUES = [{"issue_id": "25-110:I01", "name": "Lower 900 MHz", "description": "band plan"}]
CANDS = [{"id": 7, "page": 3, "text": "The swap causes harmful interference."}]

def test_build_prompt_contains_issue_and_chunk():
    p = build_prompt(ISSUES, CANDS)
    assert "25-110:I01" in p and "chunk_id=7 page=3" in p

def test_build_extraction_validates_quotes():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": "Reject.",
                          "arguments": [{"arg_type": "interference",
                                        "claim": "c", "quote": "harmful interference",
                                        "page": 3, "chunk_id": 7}],
                          "confidence": 0.8}]}
    ext, errs = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert errs == []
    assert ext["submission_id"] == "S1"
    assert ext["extractor_version"] == "extract-v1"

def test_build_extraction_flags_hallucinated_quote():
    obj = {"positions": [{"issue_id": "25-110:I01", "stance": "oppose",
                          "recommendation": None,
                          "arguments": [{"arg_type": "interference",
                                        "claim": "c", "quote": "invented text",
                                        "page": 3, "chunk_id": 7}],
                          "confidence": 0.8}]}
    _, errs = build_extraction(obj, "S1", "25-110", CANDS, {"25-110:I01"})
    assert any("not in source" in e for e in errs)

def test_state_roundtrip(tmp_path):
    p = tmp_path / "state.json"
    assert load_state(p) == {"done": []}
    save_state(p, {"done": ["S1"]})
    assert load_state(p) == {"done": ["S1"]}
```

Run: `venv/bin/python -m pytest tests/test_extract_positions.py -q` → `4 passed`.
Commit: `V2 enrichment: extraction contract + state (D53)`.

#### C2. Extraction driver (Qdrant candidates + LLM + resume)

**Files:** `tools/extract_positions.py` (append `main`)

Append:

```python
def _scroll_filing_vectors(qc, collection, sid):
    """Return [{id, vector, page, text}] for one filing from Qdrant."""
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    flt = Filter(must=[FieldCondition(key="doc_id", match=MatchValue(value=sid))])
    out, offset = [], None
    while True:
        pts, offset = qc.scroll(collection, scroll_filter=flt, limit=256,
                                offset=offset, with_payload=True, with_vectors=True)
        for p in pts:
            out.append({"id": p.id, "vector": p.vector,
                        "page": p.payload.get("page"),
                        "text": p.payload.get("text", "")})
        if offset is None:
            return out

def main():
    from qdrant_client import QdrantClient
    argv = sys.argv[1:]
    docket = argv[0] if argv and not argv[0].startswith("--") else "25-110"
    flags = {}
    for i, a in enumerate(argv):
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1); flags[k] = v
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                flags[k] = argv[i + 1]
            else:
                flags[k] = True
    limit = int(flags.get("limit", 0) or 0)
    k = int(flags.get("k", 4) or 4)
    cap = int(flags.get("cap", 40) or 40)
    only_sid = flags.get("sid")
    fresh = "fresh" in flags

    out = config.ENRICH_ROOT / docket
    ext_dir = out / "extractions"
    ext_dir.mkdir(parents=True, exist_ok=True)
    issues = json.loads((out / "issues.json").read_text())
    issue_ids = {i["issue_id"] for i in issues}
    collection = config.docket_collection(docket)

    # issue query vectors (cached)
    vec_cache = out / "issue_vectors.json"
    if vec_cache.exists():
        issue_vecs = json.loads(vec_cache.read_text())
    else:
        issue_vecs = {}
        texts = [S2P + i["name"] + " " + i.get("description", "") for i in issues]
        for i, v in zip(issues, embed(texts)):
            issue_vecs[i["issue_id"]] = v
        vec_cache.write_text(json.dumps(issue_vecs))

    # standard filings with text
    man = config.RAW_ROOT / "ecfs-filing-text" / docket / "manifest.jsonl"
    sids = sorted({r["sid"] for r in map(json.loads, man.open())
                   if r.get("status") == "ok"})
    if only_sid:
        sids = [s for s in sids if s == only_sid]
    state_path = out / ".extract_state.json"
    state = {"done": []} if fresh else load_state(state_path)
    done = set(state.get("done", []))
    todo = [s for s in sids if s not in done]
    if limit:
        todo = todo[:limit]
    print(f"{docket}: {len(todo)} filings to extract ({len(done)} done)", flush=True)

    qc = QdrantClient(url=config.QDRANT_URL, timeout=120)
    for n, sid in enumerate(todo, 1):
        filing_chunks = _scroll_filing_vectors(qc, collection, sid)
        if not filing_chunks:
            print(f"  [{n}/{len(todo)}] {sid}: no chunks, skip", flush=True)
            done.add(sid); save_state(state_path, {"done": sorted(done)}); continue
        per_issue = {}
        for i in issues:
            qv = issue_vecs[i["issue_id"]]
            per_issue[i["issue_id"]] = top_k(qv, filing_chunks, k)
        candidates = merge_candidates(per_issue, cap)
        prompt = build_prompt(issues, candidates)
        resp = chat([
            {"role": "system", "content": "You extract structured regulatory positions."},
            {"role": "user", "content": prompt}],
            max_tokens=16384, thinking=True)
        try:
            obj = parse_json(resp["content"])
        except Exception as e:
            obj = {"positions": [], "parse_error": str(e)}
        ext, errs = build_extraction(obj, sid, docket, candidates, issue_ids)
        ext["candidates"] = [
            {"issue_id": iid, "chunk_id": c["id"],
             "score": round(float(__import__("lib.candidates", fromlist=["cosine"]).cosine(
                 issue_vecs[iid], c["vector"])), 4)}
            for iid, cs in per_issue.items() for c in cs]
        (ext_dir / f"{sid}.json").write_text(json.dumps(ext, indent=1))
        done.add(sid)
        save_state(state_path, {"done": sorted(done)})
        print(f"  [{n}/{len(todo)}] {sid}: {len(ext.get('positions', []))} positions, "
              f"{len(errs)} errors", flush=True)
    print("EXTRACT_DONE", flush=True)

if __name__ == "__main__":
    main()
```

Smoke test (1 filing):
`/mnt/data/embed/venv/bin/python tools/extract_positions.py 25-110 --limit 1`
Expected: `25-110: 1 filings to extract (0 done)` then `[1/1] <sid>: N positions, M errors`, `EXTRACT_DONE`.
Verify JSON shape:
`python -c "import json,glob; f=glob.glob('/mnt/data/_ECFS_/enrichment/25-110/extractions/*.json')[0]; d=json.load(open(f)); print(sorted(d.keys())); print(len(d['positions']))"`
Commit: `V2 enrichment: extraction driver (D53)`.

#### C3. Pilot extraction (stratified sample)

Select 25 filings stratified by type and size (COMMENT, REPLY COMM, NOTICE/ex
parte, LETTER; include the 6-attachment CARMEN+ filing and 2 OCR-salvaged
filings). Write the sid list to
`/mnt/data/_ECFS_/enrichment/25-110/pilot_sids.txt` (one per line).

Run:
```bash
while read sid; do
  /mnt/data/embed/venv/bin/python tools/extract_positions.py 25-110 --sid "$sid"
done < /mnt/data/_ECFS_/enrichment/25-110/pilot_sids.txt
```
Expected: 25 extraction files in `extractions/`, each with `positions` and
`validation_errors` (target: ≥80% of files with zero validation errors).
Check:
```bash
python - <<'PY'
import json, glob, collections
fs = glob.glob('/mnt/data/_ECFS_/enrichment/25-110/extractions/*.json')
errs = collections.Counter()
for f in fs:
    d = json.load(open(f))
    for e in d.get("validation_errors", []): errs[e.split(":")[0]] += 1
print("files:", len(fs), "with errors:", sum(1 for f in fs if json.load(open(f)).get("validation_errors")))
print(errs.most_common(10))
PY
```
Commit: `V2 enrichment: pilot extraction (25 filings) (D53)`.

#### C4. Gold labeling (owner)

**Files:** `tools/export_gold_candidates.py`, `data/gold/25-110/gold_positions.jsonl`

`tools/export_gold_candidates.py` (pre-fills predictions; owner corrects):

```python
#!/usr/bin/env python3
"""Export pilot extractions as a gold-labeling worksheet (JSONL)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config

docket = sys.argv[1] if len(sys.argv) > 1 else "25-110"
out = config.ENRICH_ROOT / docket
gold = config.GOLD_ROOT / docket
gold.mkdir(parents=True, exist_ok=True)
with (gold / "gold_positions.jsonl").open("w") as fh:
    for f in sorted((out / "extractions").glob("*.json")):
        d = json.loads(f.read_text())
        for p in d.get("positions", []):
            fh.write(json.dumps({
                "submission_id": d["submission_id"],
                "issue_id": p["issue_id"],
                "stance": p["stance"],
                "recommendation": p.get("recommendation"),
                "arguments": [{"arg_type": a["arg_type"], "claim": a["claim"]}
                              for a in p.get("arguments", [])],
                "gold_note": "",
            }) + "\n")
print(f"wrote {gold / 'gold_positions.jsonl'}")
```

Run: `venv/bin/python tools/export_gold_candidates.py 25-110`.
**Owner task (manual, ~2–3 h):** open each of the 25 filings' source text and
correct every row: delete false positions, add missed positions, fix stances
and argument types, set `gold_note` for ambiguous cases. Save the corrected
file as `data/gold/25-110/gold_positions.jsonl` (same path; keep a
`gold_positions.raw.jsonl` backup of the pre-correction export).
Commit: `V2 enrichment: gold labeling worksheet + owner corrections (D53)`.

#### C5. Extraction evaluation

**Files:** `tools/eval_extraction.py`, `tests/test_eval_extraction.py`

`tools/eval_extraction.py`:

```python
#!/usr/bin/env python3
"""Score extraction against owner gold labels (positions/stance/arguments)."""
from __future__ import annotations
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config

def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3),
            "f1": round(f, 3), "tp": tp, "fp": fp, "fn": fn}

def load_gold(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]

def load_pred(ext_dir):
    out = []
    for f in sorted(Path(ext_dir).glob("*.json")):
        d = json.loads(f.read_text())
        for p in d.get("positions", []):
            out.append({"submission_id": d["submission_id"],
                        "issue_id": p["issue_id"], "stance": p["stance"],
                        "recommendation": p.get("recommendation"),
                        "arguments": p.get("arguments", [])})
    return out

def score(gold, pred):
    g = {(x["submission_id"], x["issue_id"], x["stance"]): x for x in gold}
    p = {(x["submission_id"], x["issue_id"], x["stance"]): x for x in pred}
    tp = len(set(g) & set(p))
    stance = prf(tp, len(set(p) - set(g)), len(set(g) - set(p)))
    g2 = {(x["submission_id"], x["issue_id"]): x for x in gold}
    p2 = {(x["submission_id"], x["issue_id"]): x for x in pred}
    tp2 = len(set(g2) & set(p2))
    detect = prf(tp2, len(set(p2) - set(g2)), len(set(g2) - set(p2)))
    # argument-type micro-F1 on matched positions
    gt, pt = set(), set()
    for key in set(g2) & set(p2):
        for a in g2[key]["arguments"]: gt.add((key, a["arg_type"]))
        for a in p2[key]["arguments"]: pt.add((key, a["arg_type"]))
    atp = len(gt & pt)
    arg = prf(atp, len(pt - gt), len(gt - pt))
    # recommendation presence
    gr = {k for k, x in g2.items() if x.get("recommendation")}
    pr = {k for k, x in p2.items() if x.get("recommendation")}
    rtp = len(gr & pr)
    rec = prf(rtp, len(pr - gr), len(gr - pr))
    return {"position_detection": detect, "stance_exact": stance,
            "argument_type": arg, "recommendation_presence": rec}

def main():
    docket = sys.argv[1] if len(sys.argv) > 1 else "25-110"
    gold = load_gold(config.GOLD_ROOT / docket / "gold_positions.jsonl")
    pred = load_pred(config.ENRICH_ROOT / docket / "extractions")
    report = score(gold, pred)
    print(json.dumps(report, indent=1))
    out = config.GOLD_ROOT / docket / "eval_report.json"
    out.write_text(json.dumps(report, indent=1))
    print(f"wrote {out}")

if __name__ == "__main__":
    main()
```

`tests/test_eval_extraction.py`:

```python
from tools.eval_extraction import prf, score

def test_prf():
    assert prf(8, 2, 2) == {"precision": 0.8, "recall": 0.8, "f1": 0.8,
                            "tp": 8, "fp": 2, "fn": 2}

def test_score_perfect():
    g = [{"submission_id": "S1", "issue_id": "I1", "stance": "oppose",
          "recommendation": "R", "arguments": [{"arg_type": "interference"}]}]
    p = [{"submission_id": "S1", "issue_id": "I1", "stance": "oppose",
          "recommendation": "R", "arguments": [{"arg_type": "interference"}]}]
    r = score(g, p)
    assert r["stance_exact"]["f1"] == 1.0
    assert r["argument_type"]["f1"] == 1.0
    assert r["recommendation_presence"]["f1"] == 1.0
```

Run: `venv/bin/python -m pytest tests/test_eval_extraction.py -q` → `2 passed`.
Then: `venv/bin/python tools/eval_extraction.py 25-110` → prints P/R/F1.
**Owner gate:** review metrics + a sample of extracted positions against
source. Target (pilot): position detection F1 ≥ 0.80, stance-exact F1 ≥ 0.75,
argument-type F1 ≥ 0.70, quote validity ≥ 0.95. If below, iterate prompt /
taxonomy (C1) and re-run C3–C5. Do not proceed until the owner signs off.
Commit: `V2 enrichment: extraction eval harness + pilot metrics (D53)`.

---

### Phase D — Canonicalization (dedupe arguments/recommendations)

#### D1. Canonicalization

**Files:** `tools/canonicalize_positions.py`, `tests/test_canonicalize.py`

`tools/canonicalize_positions.py`:

```python
#!/usr/bin/env python3
"""Canonicalize recommendations and arguments across filings.

Exact-normalized dedup first, then greedy cosine clustering (threshold 0.92)
on stella embeddings. Canonical id = sha1(canonical text)[:16].
"""
from __future__ import annotations
import hashlib, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.llm import embed
from lib.cluster import greedy_clusters, medoid
from lib.candidates import cosine

def norm_text(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())).strip()

def canon_id(prefix, text):
    return f"{prefix}:{hashlib.sha1(text.encode()).hexdigest()[:16]}"

def canonicalize(items, vectors, threshold=0.92):
    """items: [{key, text, issue_id, ...}] -> (canonical, mapping).

    canonical: [{id, issue_id, text, members:[key], ...}]
    mapping: {key: canonical_id}
    """
    by_issue = {}
    for it, v in zip(items, vectors):
        by_issue.setdefault(it["issue_id"], []).append((it, v))
    canonical, mapping = [], {}
    for issue_id, pairs in sorted(by_issue.items()):
        # exact-normalized dedup first
        uniq = {}
        for it, v in pairs:
            uniq.setdefault(norm_text(it["text"]), (it, v))
        items_u = [x[0] for x in uniq.values()]
        vecs_u = [x[1] for x in uniq.values()]
        ids = [it["key"] for it in items_u]
        clusters = greedy_clusters(ids, vecs_u, threshold)
        for members in clusters:
            idx = [ids.index(m) for m in members]
            cvecs = [vecs_u[i] for i in idx]
            citems = [items_u[i] for i in idx]
            med = medoid(members, cvecs)
            text = next(it["text"] for it in citems if it["key"] == med)
            cid = canon_id("rec" if citems[0].get("kind") == "rec" else "arg", text)
            entry = {"id": cid, "issue_id": issue_id, "text": text,
                     "members": members}
            if citems[0].get("kind") == "arg":
                # majority arg_type
                types = [it.get("arg_type", "other") for it in citems]
                entry["arg_type"] = max(sorted(set(types)), key=types.count)
            canonical.append(entry)
            for m in members:
                mapping[m] = cid
    return canonical, mapping

def main():
    docket = sys.argv[1] if len(sys.argv) > 1 else "25-110"
    out = config.ENRICH_ROOT / docket
    recs, args = [], []
    for f in sorted((out / "extractions").glob("*.json")):
        d = json.loads(f.read_text())
        for pi, p in enumerate(d.get("positions", [])):
            if p.get("recommendation"):
                recs.append({"key": f"{d['submission_id']}|{p['issue_id']}|{pi}|rec",
                             "kind": "rec", "issue_id": p["issue_id"],
                             "text": p["recommendation"]})
            for ai, a in enumerate(p.get("arguments", [])):
                args.append({"key": f"{d['submission_id']}|{p['issue_id']}|{pi}|{ai}",
                             "kind": "arg", "issue_id": p["issue_id"],
                             "text": a["claim"], "arg_type": a["arg_type"]})
    rec_vecs = embed([r["text"] for r in recs]) if recs else []
    arg_vecs = embed([a["text"] for a in args]) if args else []
    rec_c, rec_map = canonicalize(recs, rec_vecs) if recs else ([], {})
    arg_c, arg_map = canonicalize(args, arg_vecs) if args else ([], {})
    (out / "canonical_recommendations.json").write_text(json.dumps(rec_c, indent=1))
    (out / "canonical_arguments.json").write_text(json.dumps(arg_c, indent=1))
    (out / "canonical_map.json").write_text(json.dumps({"rec": rec_map, "arg": arg_map}, indent=1))
    print(f"recommendations: {len(recs)} -> {len(rec_c)} canonical")
    print(f"arguments: {len(args)} -> {len(arg_c)} canonical")

if __name__ == "__main__":
    main()
```

`tests/test_canonicalize.py`:

```python
from tools.canonicalize_positions import canonicalize, norm_text

def test_exact_dedup_and_cluster():
    items = [
        {"key": "a", "kind": "rec", "issue_id": "I1", "text": "Reject the swap."},
        {"key": "b", "kind": "rec", "issue_id": "I1", "text": "reject the swap"},
        {"key": "c", "kind": "rec", "issue_id": "I1", "text": "Study interference first."},
    ]
    vecs = [[1, 0], [0.99, 0.01], [0, 1]]
    canonical, mapping = canonicalize(items, vecs, threshold=0.92)
    assert len(canonical) == 2
    assert mapping["a"] == mapping["b"] != mapping["c"]

def test_norm_text():
    assert norm_text("  Reject, the SWAP! ") == "reject the swap"
```

Run: `venv/bin/python -m pytest tests/test_canonicalize.py -q` → `2 passed`.
Then: `venv/bin/python tools/canonicalize_positions.py 25-110` → prints
`recommendations: N -> M canonical` and `arguments: N -> M canonical`.
Spot-check: `python -c "import json; d=json.load(open('/mnt/data/_ECFS_/enrichment/25-110/canonical_arguments.json')); print(len(d)); print(d[0]['text'][:80], d[0]['arg_type'])"`.
Commit: `V2 enrichment: canonicalization (D53)`.

---

### Phase E — Graph write

#### E1. Schema constraints

**Files:** `lib/graph.py`, `tests/test_schema_enrichment.py`

Add to `SCHEMA` in `lib/graph.py`:

```python
    # V2 enrichment (D53)
    "CREATE CONSTRAINT issue_id IF NOT EXISTS FOR (i:Issue) REQUIRE i.issue_id IS UNIQUE",
    "CREATE CONSTRAINT recommendation_id IF NOT EXISTS FOR (r:Recommendation) REQUIRE r.rec_id IS UNIQUE",
    "CREATE CONSTRAINT argument_id IF NOT EXISTS FOR (a:Argument) REQUIRE a.arg_id IS UNIQUE",
    "CREATE CONSTRAINT position_id IF NOT EXISTS FOR (p:Position) REQUIRE p.position_id IS UNIQUE",
```

`tests/test_schema_enrichment.py`:

```python
from lib.graph import run

def test_enrichment_constraints_exist():
    names = {r["name"] for r in run("SHOW CONSTRAINTS YIELD name")}
    assert {"issue_id", "recommendation_id", "argument_id", "position_id"} <= names
```

Run: `venv/bin/python -m pytest tests/test_schema_enrichment.py -q` → `1 passed`.
Then: `venv/bin/python lib/graph.py` → `schema ok: N constraints/indexes`.
Commit: `V2 enrichment: schema constraints (D53)`.

#### E2. Loader

**Files:** `load/load_enrichment.py`, `tests/test_enrichment_loader.py`

`load/load_enrichment.py`:

```python
#!/usr/bin/env python3
"""Load V2 enrichment (issues/positions/recommendations/arguments) into Neo4j.

Idempotent (MERGE). Additive; extracted nodes/edges are tagged with
extractor + source_document and can be deleted by tag. Never touches
structural edges (D27/W10).
"""
from __future__ import annotations
import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import driver

def pos_id(sid, issue_id, stance, rec_text):
    raw = f"{sid}|{issue_id}|{stance}|{rec_text or ''}"
    return "pos:" + hashlib.sha1(raw.encode()).hexdigest()[:20]

def load_rows(root: Path):
    issues = json.loads((root / "issues.json").read_text())
    recs = json.loads((root / "canonical_recommendations.json").read_text())
    args = json.loads((root / "canonical_arguments.json").read_text())
    cmap = json.loads((root / "canonical_map.json").read_text())
    positions, discusses = [], []
    for f in sorted((root / "extractions").glob("*.json")):
        d = json.loads(f.read_text())
        sid = d["submission_id"]
        for c in d.get("candidates", []):
            discusses.append({"sid": sid, "issue_id": c["issue_id"],
                              "confidence": c.get("score", 0.0),
                              "extractor": "stella_en_1.5B_v5",
                              "method": "vector-candidate"})
        for pi, p in enumerate(d.get("positions", [])):
            rec_text = p.get("recommendation")
            rec_key = f"{sid}|{p['issue_id']}|{pi}|rec"
            rec_id = cmap.get("rec", {}).get(rec_key)
            pargs = []
            for ai, a in enumerate(p.get("arguments", [])):
                akey = f"{sid}|{p['issue_id']}|{pi}|{ai}"
                pargs.append({"arg_id": cmap.get("arg", {}).get(akey),
                              "quote": a.get("quote"), "page": a.get("page"),
                              "confidence": p.get("confidence", 0.0)})
            positions.append({
                "position_id": pos_id(sid, p["issue_id"], p["stance"], rec_text),
                "sid": sid, "issue_id": p["issue_id"], "stance": p["stance"],
                "confidence": p.get("confidence", 0.0),
                "page": (p.get("quotes") or [{}])[0].get("page"),
                "quote": (p.get("quotes") or [{}])[0].get("quote"),
                "extractor": d.get("extractor"),
                "extractor_version": d.get("extractor_version"),
                "method": "llm-extract-v1",
                "extracted_at": d.get("extracted_at"),
                "rec_id": rec_id,
                "rec_quote": rec_text,
                "arguments": [a for a in pargs if a["arg_id"]],
            })
    return issues, recs, args, positions, discusses

def main():
    argv = sys.argv[1:]
    docket = argv[0] if argv and not argv[0].startswith("--") else "25-110"
    flags = {}
    for i, a in enumerate(argv):
        if a.startswith("--"):
            k = a[2:]
            if "=" in k: k, v = k.split("=", 1); flags[k] = v
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                flags[k] = argv[i + 1]; i += 1
            else: flags[k] = True
    root = Path(flags.get("root") or (config.ENRICH_ROOT / docket))
    dry = "dry-run" in flags
    issues, recs, args, positions, discusses = load_rows(root)
    print(f"issues={len(issues)} recs={len(recs)} args={len(args)} "
          f"positions={len(positions)} discusses={len(discusses)}")
    if dry:
        return 0
    with driver().session() as s:
        s.execute_write(lambda tx: tx.run(
            "UNWIND $rows AS row "
            "MERGE (i:Issue {issue_id: row.issue_id}) "
            "SET i.name=row.name, i.category=row.category, "
            "    i.description=row.description, i.docket=row.docket, "
            "    i.source=row.source, i.noi_para=row.noi_para",
            rows=issues))
        s.execute_write(lambda tx: tx.run(
            "UNWIND $rows AS row "
            "MERGE (r:Recommendation {rec_id: row.id}) "
            "SET r.text=row.text, r.issue_id=row.issue_id, "
            "    r.mention_count=size(row.members)",
            rows=recs))
        s.execute_write(lambda tx: tx.run(
            "UNWIND $rows AS row "
            "MERGE (a:Argument {arg_id: row.id}) "
            "SET a.text=row.text, a.issue_id=row.issue_id, "
            "    a.arg_type=row.arg_type, a.mention_count=size(row.members)",
            rows=args))
        s.execute_write(lambda tx: tx.run(
            "UNWIND $rows AS row "
            "MERGE (f:Filing {submission_id: row.sid}) "
            "MERGE (i:Issue {issue_id: row.issue_id}) "
            "MERGE (f)-[d:DISCUSSES]->(i) "
            "SET d.confidence=row.confidence, d.extractor=row.extractor, "
            "    d.method=row.method, d.source_document=row.sid, "
            "    d.extracted_at=$ts",
            rows=discusses, ts=__import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime())))
        s.execute_write(lambda tx: tx.run(
            "UNWIND $rows AS row "
            "MERGE (f:Filing {submission_id: row.sid}) "
            "MERGE (i:Issue {issue_id: row.issue_id}) "
            "MERGE (p:Position {position_id: row.position_id}) "
            "SET p.stance=row.stance, p.confidence=row.confidence, "
            "    p.page=row.page, p.quote=row.quote, "
            "    p.extractor=row.extractor, "
            "    p.extractor_version=row.extractor_version, "
            "    p.method=row.method, p.extracted_at=row.extracted_at "
            "MERGE (f)-[t:TAKES_POSITION]->(p) "
            "SET t.source_document=row.sid, t.extractor=row.extractor, "
            "    t.extractor_version=row.extractor_version, "
            "    t.method=row.method, t.confidence=row.confidence, "
            "    t.extracted_at=row.extracted_at "
            "MERGE (p)-[o:ON_ISSUE]->(i) "
            "SET o.source_document=row.sid, o.extractor=row.extractor, "
            "    o.extractor_version=row.extractor_version, "
            "    o.method=row.method, o.confidence=row.confidence, "
            "    o.extracted_at=row.extracted_at "
            "WITH p, row WHERE row.rec_id IS NOT NULL "
            "MERGE (r:Recommendation {rec_id: row.rec_id}) "
            "MERGE (p)-[e:RECOMMENDS]->(r) "
            "SET e.source_document=row.sid, e.page=row.page, "
            "    e.quote=row.rec_quote, e.extractor=row.extractor, "
            "    e.confidence=row.confidence, e.method=row.method, "
            "    e.extracted_at=row.extracted_at",
            rows=positions))
        s.execute_write(lambda tx: tx.run(
            "UNWIND $rows AS row "
            "UNWIND row.arguments AS a "
            "MATCH (p:Position {position_id: row.position_id}) "
            "MATCH (arg:Argument {arg_id: a.arg_id}) "
            "MERGE (p)-[e:SUPPORTED_BY]->(arg) "
            "SET e.source_document=row.sid, e.page=a.page, e.quote=a.quote, "
            "    e.extractor=row.extractor, e.confidence=a.confidence, "
            "    e.method=row.method, e.extracted_at=row.extracted_at",
            rows=positions))
    print("LOAD_DONE")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
```

`tests/test_enrichment_loader.py` (graph test; cleans up after itself):

```python
import json, subprocess, sys
from pathlib import Path
from lib.graph import run, run_write

def test_loader_idempotent(tmp_path):
    root = tmp_path / "25-110"
    (root / "extractions").mkdir(parents=True)
    (root / "issues.json").write_text(json.dumps([
        {"issue_id": "TEST:I01", "name": "Test issue", "category": "other",
         "description": "", "docket": "25-110", "source": "noi_question",
         "noi_para": 1, "quote": "q"}]))
    (root / "canonical_recommendations.json").write_text(json.dumps([
        {"id": "rec:test", "issue_id": "TEST:I01", "text": "Do it.", "members": ["k"]}]))
    (root / "canonical_arguments.json").write_text(json.dumps([
        {"id": "arg:test", "issue_id": "TEST:I01", "text": "Because.",
         "arg_type": "other", "members": ["k"]}]))
    (root / "canonical_map.json").write_text(json.dumps({"rec": {}, "arg": {}}))
    ext = {"submission_id": "TESTSID", "docket": "25-110",
           "extractor": "test", "extractor_version": "test",
           "extracted_at": "2026-01-01T00:00:00Z", "candidates": [],
           "positions": [{"issue_id": "TEST:I01", "stance": "oppose",
                         "recommendation": None, "arguments": [],
                         "quotes": [{"quote": "q", "page": 1}],
                         "confidence": 0.5}]}
    (root / "extractions" / "TESTSID.json").write_text(json.dumps(ext))
    cmd = [sys.executable, "load/load_enrichment.py", "25-110", "--root", str(root)]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    q = "MATCH (p:Position) WHERE p.position_id STARTS WITH 'pos:' AND EXISTS { MATCH (:Filing {submission_id:'TESTSID'})-[:TAKES_POSITION]->(p) } RETURN count(p) AS c"
    n1 = run(q)[0]["c"]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    n2 = run(q)[0]["c"]
    assert n1 == n2 == 1
    run_write("MATCH (f:Filing {submission_id:'TESTSID'}) DETACH DELETE f")
    run_write("MATCH (i:Issue {issue_id:'TEST:I01'}) DETACH DELETE i")
    run_write("MATCH (r:Recommendation {rec_id:'rec:test'}) DETACH DELETE r")
    run_write("MATCH (a:Argument {arg_id:'arg:test'}) DETACH DELETE a")
    run_write("MATCH (p:Position) WHERE NOT (:Filing)-[:TAKES_POSITION]->(p) DETACH DELETE p")
```

Run: `venv/bin/python -m pytest tests/test_enrichment_loader.py -q` → `1 passed`.
Then backup + real load:
`load/backup_db.sh` → `neo4j ready` and a new dump in `/mnt/data/_ECFS_/backups/`.
`venv/bin/python load/load_enrichment.py 25-110` → prints counts + `LOAD_DONE`.
Verify:
```bash
venv/bin/python - <<'PY'
from lib.graph import run
for label in ("Issue","Recommendation","Argument","Position"):
    print(label, run(f"MATCH (n:{label}) RETURN count(n) AS c")[0]["c"])
print("positions by stance:")
for r in run("MATCH (p:Position) RETURN p.stance AS s, count(*) AS c ORDER BY c DESC"):
    print(" ", r["s"], r["c"])
PY
```
Commit: `V2 enrichment: graph loader + idempotency test (D53)`.

#### E3. Validation invariants W9/W10/W11

**Files:** `tools/validate_graph.py`, `tests/test_validate_enrichment.py`

Add inside `main()` in `tools/validate_graph.py` (before the final `print()`):

```python
    # W9: every extracted edge carries provenance
    bad = run(
        "MATCH ()-[r]->() WHERE type(r) IN "
        "['DISCUSSES','TAKES_POSITION','ON_ISSUE','RECOMMENDS','SUPPORTED_BY'] "
        "AND (r.source_document IS NULL OR r.extractor IS NULL "
        "     OR r.confidence IS NULL) "
        "RETURN count(r) AS c")[0]["c"]
    check("W9 extracted-edge-provenance", bad == 0,
          f"{bad} extracted edges missing provenance")

    # W10: extraction never re-assigns structural facts (D27 extended)
    bad = run(
        "MATCH ()-[r]->() WHERE type(r) IN "
        "['FILED_IN','FILED_BY','REPRESENTED_BY','COMPRISES','IN_PROCEEDING',"
        "'ESTABLISHED_BY','AMENDED_BY'] AND r.extractor IS NOT NULL "
        "RETURN count(r) AS c")[0]["c"]
    check("W10 no-structural-reassignment", bad == 0,
          f"{bad} structural edges carry extractor tags")

    # W11: no orphan Position nodes
    bad = run(
        "MATCH (p:Position) WHERE NOT (:Filing)-[:TAKES_POSITION]->(p) "
        "OR NOT (p)-[:ON_ISSUE]->(:Issue) RETURN count(p) AS c")[0]["c"]
    check("W11 no-orphan-positions", bad == 0, f"{bad} orphan Position nodes")
```

`tests/test_validate_enrichment.py`:

```python
import subprocess, sys
from pathlib import Path

def test_validation_passes():
    res = subprocess.run([sys.executable, "tools/validate_graph.py"],
                         capture_output=True, text=True, timeout=600)
    assert res.returncode == 0, res.stdout[-2000:]
    assert "W9 extracted-edge-provenance" in res.stdout
    assert "W10 no-structural-reassignment" in res.stdout
    assert "W11 no-orphan-positions" in res.stdout
```

Run: `venv/bin/python tools/validate_graph.py` → ends `VALIDATION PASSED` with
W9/W10/W11 PASS lines (now 11/11).
Commit: `V2 enrichment: W9/W10/W11 invariants (D53)`.

---

### Phase F — Summaries + query surface

#### F1. Per-issue summaries (GraphRAG-style community summaries)

**Files:** `tools/summarize_issues.py`, `tests/test_summarize_issues.py`

`tools/summarize_issues.py`:

```python
#!/usr/bin/env python3
"""Generate per-issue summaries (the GraphRAG community-summary layer).

Summaries are stored in Qdrant (fcc_<docket>_summaries) and raw disk; Neo4j
holds only summary_ref/summary_ts/summary_extractor (text-out-of-graph rule).
"""
from __future__ import annotations
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import run, run_write
from lib.llm import chat, embed
from qdrant_client import QdrantClient, models

PROMPT = """Summarize the record on this FCC issue for a research analyst.
Issue: {name} ({issue_id})
Positions ({n}): {positions}
Recommendations: {recs}
Return ONLY JSON: {{"summary":"...","key_supporters":["..."],"key_opposers":["..."]}}
"""

def build_prompt(issue, positions, recs):
    return PROMPT.format(name=issue["name"], issue_id=issue["issue_id"],
                         n=len(positions),
                         positions=json.dumps(positions)[:12000],
                         recs=json.dumps(recs)[:4000])

def main():
    docket = sys.argv[1] if len(sys.argv) > 1 else "25-110"
    out = config.ENRICH_ROOT / docket / "summaries"
    out.mkdir(parents=True, exist_ok=True)
    issues = run("MATCH (i:Issue {docket:$d}) RETURN i.issue_id AS issue_id, "
                 "i.name AS name", d=docket)
    qc = QdrantClient(url=config.QDRANT_URL, timeout=120)
    col = config.docket_collection(docket) + "_summaries"
    if not qc.collection_exists(col):
        qc.create_collection(col, vectors_config=models.VectorParams(
            size=1024, distance=models.Distance.COSINE))
    for i in issues:
        positions = run(
            "MATCH (f:Filing)-[:TAKES_POSITION]->(p:Position)-[:ON_ISSUE]->"
            "(i:Issue {issue_id:$id}) "
            "OPTIONAL MATCH (f)-[:FILED_BY]->(filer:Filer) "
            "RETURN filer.canonical_name AS filer, p.stance AS stance, "
            "p.quote AS quote, p.page AS page", id=i["issue_id"])
        recs = run(
            "MATCH (p:Position)-[:ON_ISSUE]->(:Issue {issue_id:$id})"
            "-[:RECOMMENDS]->(r:Recommendation) "
            "RETURN DISTINCT r.text AS text", id=i["issue_id"])
        prompt = build_prompt(i, positions, recs)
        resp = chat([{"role": "user", "content": prompt}],
                    max_tokens=8192, thinking=True)
        from lib.llm import parse_json
        obj = parse_json(resp["content"])
        payload = {"issue_id": i["issue_id"], "docket": docket,
                   "summary": obj.get("summary", ""),
                   "key_supporters": obj.get("key_supporters", []),
                   "key_opposers": obj.get("key_opposers", []),
                   "positions": len(positions),
                   "extractor": config.LLM_MODEL,
                   "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        (out / f"{i['issue_id'].replace(':', '_')}.json").write_text(
            json.dumps(payload, indent=1))
        vec = embed([payload["summary"]])[0]
        qc.upsert(col, points=[models.PointStruct(
            id=abs(hash(i["issue_id"])) % (2**63),
            vector=vec,
            payload={"issue_id": i["issue_id"], "docket": docket,
                     "text": payload["summary"],
                     "key_supporters": payload["key_supporters"],
                     "key_opposers": payload["key_opposers"]})])
        run_write(
            "MATCH (i:Issue {issue_id:$id}) SET i.summary_ref=$ref, "
            "i.summary_ts=$ts, i.summary_extractor=$ex",
            id=i["issue_id"], ref=f"qdrant:{col}:{i['issue_id']}",
            ts=payload["ts"], ex=config.LLM_MODEL)
        print(f"  {i['issue_id']}: {len(positions)} positions, "
              f"{len(payload['summary'])} chars", flush=True)
    print("SUMMARIES_DONE")

if __name__ == "__main__":
    main()
```

`tests/test_summarize_issues.py`:

```python
from tools.summarize_issues import build_prompt

def test_prompt_contains_issue_and_counts():
    p = build_prompt({"issue_id": "25-110:I01", "name": "Lower 900 MHz"},
                     [{"filer": "A", "stance": "oppose"}], [{"text": "Reject"}])
    assert "25-110:I01" in p and "Lower 900 MHz" in p
    assert '"positions": 1' in p or "Positions (1)" in p
```

Run: `venv/bin/python -m pytest tests/test_summarize_issues.py -q` → `1 passed`.
Then: `venv/bin/python tools/summarize_issues.py 25-110` → one line per issue +
`SUMMARIES_DONE`. Verify:
`venv/bin/python -c "from lib.graph import run; print(run('MATCH (i:Issue) WHERE i.summary_ref IS NOT NULL RETURN count(i) AS c')[0]['c'])"`
→ equals the number of issues.
Commit: `V2 enrichment: per-issue summaries (D53)`.

#### F2. Inventory Cypher queries

**Files:** `queries/12-issue-inventory.cypher`,
`queries/13-issue-arguments.cypher`, `tests/test_issue_inventory.py`

`queries/12-issue-inventory.cypher`:

```cypher
// Issue inventory: one row per position, with recommendation + provenance
MATCH (i:Issue {docket: $docket})
OPTIONAL MATCH (f:Filing)-[:TAKES_POSITION]->(p:Position)-[:ON_ISSUE]->(i)
OPTIONAL MATCH (f)-[:FILED_BY]->(filer:Filer)
OPTIONAL MATCH (p)-[:RECOMMENDS]->(r:Recommendation)
RETURN i.issue_id AS issue_id, i.name AS issue,
       filer.canonical_name AS filer, p.stance AS stance,
       r.text AS recommendation, p.page AS page, p.quote AS quote,
       f.submission_id AS filing, p.confidence AS confidence
ORDER BY i.issue_id, filer, stance
```

`queries/13-issue-arguments.cypher`:

```cypher
// Arguments for one issue, with filer, stance, and evidence
MATCH (i:Issue {issue_id: $issue_id})<-[:ON_ISSUE]-(p:Position)
      <-[:TAKES_POSITION]-(f:Filing)-[:FILED_BY]->(filer:Filer)
OPTIONAL MATCH (p)-[:SUPPORTED_BY]->(a:Argument)
RETURN filer.canonical_name AS filer, p.stance AS stance,
       a.arg_type AS arg_type, a.text AS argument,
       p.quote AS quote, p.page AS page, f.submission_id AS filing
ORDER BY filer, a.arg_type
```

`tests/test_issue_inventory.py`:

```python
from lib.graph import run

def test_inventory_shape():
    rows = run("""
        MATCH (i:Issue {docket:'25-110'})
        OPTIONAL MATCH (f:Filing)-[:TAKES_POSITION]->(p:Position)-[:ON_ISSUE]->(i)
        OPTIONAL MATCH (f)-[:FILED_BY]->(filer:Filer)
        OPTIONAL MATCH (p)-[:RECOMMENDS]->(r:Recommendation)
        RETURN i.issue_id AS issue_id, i.name AS issue,
               filer.canonical_name AS filer, p.stance AS stance,
               r.text AS recommendation, p.page AS page, p.quote AS quote,
               f.submission_id AS filing, p.confidence AS confidence
        LIMIT 5""")
    assert rows, "no inventory rows — did the loader run?"
    assert {"issue_id", "filer", "stance", "recommendation", "filing"} <= set(rows[0])
```

Run: `venv/bin/python -m pytest tests/test_issue_inventory.py -q` → `1 passed`.
Commit: `V2 enrichment: inventory queries (D53)`.

#### F3. Research API endpoints

**Files:** `load/research_api.py`, `tests/test_service.py`

Append to `load/research_api.py`:

```python
@app.get("/docket/{bureau_id}/issues")
def docket_issues(bureau_id: str):
    rows = q(
        "MATCH (i:Issue {docket:$b}) "
        "OPTIONAL MATCH (i)<-[:ON_ISSUE]-(p:Position) "
        "RETURN i.issue_id AS issue_id, i.name AS name, i.category AS category, "
        "count(DISTINCT p) AS positions, "
        "count(DISTINCT CASE WHEN p.stance='support' THEN p END) AS support, "
        "count(DISTINCT CASE WHEN p.stance='oppose' THEN p END) AS oppose "
        "ORDER BY i.issue_id", b=bureau_id)
    if not rows:
        raise HTTPException(404, f"no issues for {bureau_id}")
    return {"docket": bureau_id, "issues": rows}

@app.get("/issue/{issue_id}/inventory")
def issue_inventory(issue_id: str):
    rows = q(
        "MATCH (i:Issue {issue_id:$id}) "
        "OPTIONAL MATCH (f:Filing)-[:TAKES_POSITION]->(p:Position)-[:ON_ISSUE]->(i) "
        "OPTIONAL MATCH (f)-[:FILED_BY]->(filer:Filer) "
        "OPTIONAL MATCH (p)-[:RECOMMENDS]->(r:Recommendation) "
        "RETURN i.issue_id AS issue_id, i.name AS issue, "
        "filer.canonical_name AS filer, p.stance AS stance, "
        "r.text AS recommendation, p.page AS page, p.quote AS quote, "
        "f.submission_id AS filing, p.confidence AS confidence "
        "ORDER BY filer, stance", id=issue_id)
    if not rows:
        raise HTTPException(404, f"issue {issue_id} not found")
    return {"issue_id": issue_id, "inventory": rows}

@app.get("/issue/{issue_id}/summary")
def issue_summary(issue_id: str):
    rows = q(
        "MATCH (i:Issue {issue_id:$id}) "
        "RETURN i.issue_id AS issue_id, i.name AS name, "
        "i.summary_ref AS summary_ref, i.summary_ts AS summary_ts", id=issue_id)
    if not rows:
        raise HTTPException(404, f"issue {issue_id} not found")
    return rows[0]
```

Append to `tests/test_service.py`:

```python
def test_issue_endpoints():
    d = get("/docket/25-110/issues")
    assert d["docket"] == "25-110"
    assert len(d["issues"]) > 0
    iid = d["issues"][0]["issue_id"]
    inv = get(f"/issue/{iid}/inventory")
    assert inv["issue_id"] == iid
    assert "inventory" in inv
    s = get(f"/issue/{iid}/summary")
    assert s["issue_id"] == iid
```

Restart + test:
`systemctl --user restart ecfs-research.service`
`venv/bin/python -m pytest tests/test_service.py -q` → all pass (existing + new).
Manual check:
`curl -s localhost:8005/docket/25-110/issues | python -m json.tool | head -30`
Commit: `V2 enrichment: research API issue endpoints (D53)`.

---

### Phase G — Full-docket run + owner gate

#### G1. Full extraction

Only after the C5 eval gate passes.

```bash
load/backup_db.sh
/mnt/data/embed/venv/bin/python tools/extract_positions.py 25-110
venv/bin/python tools/canonicalize_positions.py 25-110
venv/bin/python load/load_enrichment.py 25-110
venv/bin/python tools/summarize_issues.py 25-110
venv/bin/python tools/validate_graph.py
```
Expected: extraction resumes from `.extract_state.json` (pilot sids skipped),
canonical counts printed, `LOAD_DONE`, `SUMMARIES_DONE`,
`VALIDATION PASSED` (11/11).

#### G2. Final eval + owner packet

```bash
venv/bin/python tools/eval_extraction.py 25-110
venv/bin/python -m pytest tests/ -q
```
Expected: eval report written; tests pass (existing 38 + new).
Produce `docs/V2_GRAPH_ENRICHMENT_EVAL.md` with: extraction metrics, 10
spot-checked positions (quote + source page), the inventory query output for
25-110, known failure modes, and a scale recommendation.

**HARD GATE (Decision 5):** owner reviews the eval packet. No scaling to
16-142, 24-240, or corpus-wide until written approval. Record the decision in
NOTES.md (D53 addendum) and `docs/PROGRESS.md`.

---

## Tests / validation summary

| Layer | Command | Expected |
|---|---|---|
| Pure unit tests | `venv/bin/python -m pytest tests/test_extract_schema.py tests/test_llm.py tests/test_candidates.py tests/test_cluster.py tests/test_extract_issues.py tests/test_extract_positions.py tests/test_canonicalize.py tests/test_eval_extraction.py tests/test_config_enrichment.py -q` | all pass |
| Graph tests | `venv/bin/python -m pytest tests/test_schema_enrichment.py tests/test_enrichment_loader.py tests/test_issue_inventory.py tests/test_validate_enrichment.py -q` | all pass |
| Service tests | `systemctl --user restart ecfs-research.service && venv/bin/python -m pytest tests/test_service.py -q` | all pass |
| Full suite | `venv/bin/python -m pytest tests/ -q` | 38 baseline + new, all pass |
| Graph invariants | `venv/bin/python tools/validate_graph.py` | `VALIDATION PASSED` (11/11) |
| Extraction quality | `venv/bin/python tools/eval_extraction.py 25-110` | P/R/F1 report + `eval_report.json` |
| Idempotency | run `load/load_enrichment.py` twice | node/edge counts unchanged |

---

## Risks, tradeoffs, open questions

### Risks and mitigations

| Risk | Mitigation |
|---|---|
| LLM hallucinates positions/quotes | Strict JSON schema; verbatim-quote validation against candidate text; one repair retry; `validation_errors` stored; gold eval gate |
| Oppose class is weaker (Eidelman & Grom: F1 0.65–0.70) | Per-class metrics in eval; oversample oppose in gold set; lower auto-accept threshold for oppose (route to REVIEW) |
| Issue granularity wrong (too broad/narrow) | Owner reviews `issues.json` before extraction; `emergent` issue path for new topics; re-ground at Phase G |
| Entity resolution errors compound | D24 exact `norm_key` only; fuzzy → REVIEW; positions attach to Filing (structural), filer resolved via existing FILED_BY |
| Extraction cost at corpus scale | Vector candidate pre-selection (top-k per issue); resumable watermarks; single worker; pilot measures per-filing cost before scale |
| Duplicate arguments crowd inventory | Embedding canonicalization (threshold 0.92) + exact-normalized dedup; `mention_count` preserves breadth |
| Cross-filing duplicate text (NAB re-files) | Optional text-hash dedupe at index time (Open Question Q4) |
| Summary drift / hallucination | Summaries generated from graph rows only (not raw corpus); `summary_ref` + timestamp; regenerate on change |
| TRX50 availability | Retry/backoff in `lib/llm.py`; resumable state; extraction is idempotent per filing |
| Scope creep | Hard owner gate at C5 and G2; no scale without written approval |

### Tradeoffs

- **Position node vs. POSITIONS edge (scope §5).** This plan uses a
  `Position` node because a filing can take multiple stances on one issue
  (support part, oppose part) and each needs its own provenance +
  recommendation/argument links. If the owner prefers the simpler
  `POSITIONS` edge, the loader and queries change but extraction does not.
- **Candidate chunks vs. whole-document extraction.** Pilot uses top-k
  chunks per issue (cheap, citation-grounded). Whole-document calls (1M
  context) may improve cross-section coherence; A/B on 10 filings before
  deciding (measure F1 delta and cost).
- **Canonical text in Neo4j.** Short canonical labels/quotes live on nodes
  and edges for query convenience; source text stays out. If the owner reads
  "text never enters Neo4j" strictly, move canonical text to Qdrant and keep
  only hashes/labels in the graph (queries then join via Qdrant).
- **Summaries in Qdrant, not Neo4j.** Respects the text-out-of-graph rule;
  Neo4j holds `summary_ref`.

### Open questions for the owner

1. **Q1 — Position modeling:** Position node (this plan) or POSITIONS edge
   (scope §5)?
2. **Q2 — Issue granularity:** NOI question-level (this plan) or finer
   sub-issues? How should emergent issues be admitted (REVIEW queue?)?
3. **Q3 — Text in graph:** are short canonical labels + evidence quotes
   acceptable on nodes/edges, or must all text live outside Neo4j?
4. **Q4 — Cross-filing dedupe:** dedupe identical text across filings at
   index time (cleaner retrieval, loses "who re-filed what"), or keep all
   and dedupe only at query time?
5. **Q5 — Gold size:** 25 filings (this plan) or 50 for the gold set?
6. **Q6 — Stance taxonomy:** is `mixed / conditional / neutral / unclear`
   the right label set, or should `conditional` be modeled as
   support-with-conditions only?

---

## Rollback

- All enrichment writes are additive and tagged `extractor`/`method`.
- Delete enrichment only:
  ```cypher
  MATCH ()-[r]->() WHERE r.extractor IS NOT NULL DELETE r;
  MATCH (n) WHERE n:Issue OR n:Recommendation OR n:Argument OR n:Position
  DETACH DELETE n;
  ```
- Structural graph (Filing/Filer/Proceeding/FR/eCFR) is untouched by
  construction (W10 enforces this).
- Restore from the pre-Phase-E dump in `/mnt/data/_ECFS_/backups/` if needed.

---

## Effort estimate

| Phase | Agent time | Unattended |
|---|---|---|
| A Foundations | 1–2 h | — |
| B Issue spine | 1 h | minutes |
| C Extraction + gold + eval | 1–2 days | ~1–3 h pilot inference |
| D Canonicalization | 2–3 h | minutes |
| E Graph write | 3–4 h | minutes |
| F Summaries + API | 3–4 h | ~30 min |
| G Full docket + gate | 0.5 day | ~3–6 h extraction |
| **Total** | **~3–4 days** | mostly unattended |

---

## Scale gate (after G2)

Only with written owner approval: extend to WT 24-240 (2,057 filings, the
other half of the PNT record), then 16-142 (ATSC 3.0 / BPS bridge), then
corpus-wide. Re-run the same phase gates per docket; do not batch-skip eval.