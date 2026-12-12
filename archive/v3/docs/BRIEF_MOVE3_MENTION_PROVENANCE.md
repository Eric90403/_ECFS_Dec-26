# Brief — Move 3: mention-level provenance (`filer_name_raw`, `id_submission`, `as_of`)

**You are working in `/home/eric/_ECFS_`. Read-only on Neo4j; you may edit repo files.**
Read `docs/IDENTITY_EVIDENCE_MODEL.md` §5.1 first — this brief implements it.

## Why

ECFS stores filer names as free text typed by humans, and supplies **no filer
identifier at all** — `filers[]` in the ECFS API is a bare `{name}` string. The
only stable handles are `id_submission` (per filing) and the docket.

The v3 pipeline currently **throws away the raw string at extraction time**:
`FDG3Mention.name` holds the *cleaned* surface form the LLM produced, so the
string ECFS actually recorded is unrecoverable from the graph. That blocks every
downstream identity fix — you cannot audit a merge, or trace a name back to its
filing, if the original evidence is gone.

v1 already does this correctly: it keeps `filer_name_raw` on its `FILED_BY` /
`REPRESENTED_BY` edges. v3 must match that discipline.

## Task

Add three properties to every `FDG3Mention` node:

| Property | Value | Source |
|---|---|---|
| `filer_name_raw` | the ECFS filer string **verbatim**, never normalized | `document.filer` |
| `id_submission` | the filing the mention came from | the bundle's `submission_id` |
| `as_of` | the filing date | `document.date` |

## Where

`load/load_v3_graph.py`, function `load_filing(b)`. The mention rows are built
around lines 154-162 (`bnode("FDG3Mention", "mention_id", [...])`). `sid` is
already bound at the top of the function, and `d` is `b["document"]`.

Verified present in the bundle (`/mnt/data/_ECFS_/gold_v3/filings/*.filing.json`):

```
document.filer         = 'Wi-Fi Alliance'          <- the raw ECFS string
document.date          = '2025-04-28T16:00:49.574Z'
bundle.submission_id   = '1042817716000'
```

Do **not** derive `filer_name_raw` from `FDG3Entity.name` or from any canonical —
it must be the raw ECFS string, and it must never be normalized, lowercased, or
stripped. Its whole purpose is to preserve the un-cleaned evidence.

## Also do

1. **A test** in `tests/` proving that after loading a filing, every
   `FDG3Mention` carries the three properties, and that `filer_name_raw` equals
   the bundle's `document.filer` byte-for-byte. Follow the style of the existing
   tests in `tests/` (pytest; several read `/mnt/data/_ECFS_` and are skipped if
   the data is absent — do the same).
2. **Update `docs/PROGRESS.md`** with a dated session-log entry. The repo has a
   pre-commit hook that **rejects any commit changing code without a docs or
   NOTES.md update in the same commit** — honour it, do not use `--no-verify`.

## Constraints

- Do not modify `lib/entity_registry.py`, `lib/normalize.py`, or
  `tools/verify_lawfirms.py` — those were just changed in commits `acc949b` and
  are under separate review.
- Do not touch `load/load_doc_graph.py` (the v1 loader) or anything under
  `sandbox/`.
- Do not re-run the full ETL or `--reset` the graph. If you reload to verify, use
  the existing `--sids` flag on a single filing.
- Keep the change minimal and additive: three properties, no restructuring.

## Verify before reporting

```bash
cd /home/eric/_ECFS_
venv/bin/python -m pytest tests/ -q            # must not regress; note that
                                              # tests/test_loaders.py::test_loader_rerun_is_noop
                                              # already fails from live ETL data drift
venv/bin/python load/load_v3_graph.py --sids 1042817716000
```

Then confirm in Neo4j that a mention carries the raw string:

```cypher
MATCH (m:FDG3Mention {doc_id:'filing-1042817716000'})
RETURN m.mention_id, m.name, m.filer_name_raw, m.id_submission, m.as_of
LIMIT 5
```

Expect `filer_name_raw = 'Wi-Fi Alliance'` — identical to the raw ECFS string, not
the canonical entity name.

## Report back

State plainly: what you changed, the exact test command and its result, and the
Cypher output proving `filer_name_raw` is the raw string. If something did not
work, say so — do not describe an intention as if it were a result.
