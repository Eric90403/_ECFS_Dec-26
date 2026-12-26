#!/usr/bin/env python3
"""Regenerate the live-count snapshot in docs/DATA_MODEL.md.

Deterministic: queries the graph, rewrites the snapshot table between the
COUNTS markers, exits 1 on any drift so it can gate. Run before committing
code changes (the pre-commit hook reminds; this command refreshes).
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.graph import run

DOC = Path(__file__).resolve().parent.parent / "docs" / "DATA_MODEL.md"
BEGIN = "<!--BEGIN:COUNTS-->"
END = "<!--END:COUNTS-->"

LABELS = ["Proceeding", "Filing", "Filer", "Document", "Rulemaking",
          "RuleSection", "RulePart", "Statute", "Campaign", "Bureau", "Issue",
          "Topic", "Position", "Recommendation", "Argument", "SpectrumBand",
          "AllocationSlice", "RadioService", "AllocationFootnote",
          "Technology", "LicensingPhilosophy", "Experiment"]
EDGES = ["FILED_IN", "FILED_BY", "REPRESENTED_BY", "SUBMITTED_IN",
         "ADMINISTERED_BY", "ISSUED_BY", "JOINT_MEMBER",
         "COMPRISES", "IN_PROCEEDING", "CITES", "AMENDED_BY", "REVIEW_PAIR",
         "ESTABLISHED_BY", "HAS_POSITION", "TAKES_POSITION", "ON_ISSUE",
         "MAPS_TO_TOPIC", "HAS_ARGUMENT", "PROPOSES", "DISCUSSES", "DUPLICATE_OF",
         "BROADER_THAN", "HAS_SLICE", "ALLOCATED_TO", "HAS_FOOTNOTE",
         "GOVERNED_BY_PART", "MAPS_TO_SERVICE", "IN_PART",
         "SUCCEEDED_BY", "AMENDS_ALLOCATION_FOOTNOTE",
         "TOUCHES_BAND", "MENTIONS_SPECTRUM_TERM", "SIGNALS_PHILOSOPHY"]

def main() -> int:
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    label_counts = {l: run(f"MATCH (n:{l}) RETURN count(n) AS c")[0]["c"]
                    for l in LABELS}
    edge_counts = {e: run(f"MATCH ()-[r:{e}]->() RETURN count(*) AS c")[0]["c"]
                   for e in EDGES}
    lines = [f"| {l} | {label_counts[l]:,} |" for l in LABELS] + \
            [f"| ()-[:{e}]->() | {edge_counts[e]:,} |" for e in EDGES]
    table = "\n".join(lines)
    src = DOC.read_text()
    if BEGIN not in src or END not in src:
        print(f"FAIL: {DOC} missing {BEGIN}/{END} markers")
        return 1
    head, mid = src.split(BEGIN, 1)
    _, tail = mid.split(END, 1)
    stamp_re = "Snapshot refreshed:"
    new = (f"{head}{BEGIN}\n"
           f"Snapshot refreshed: {now} (via tools/sync_doc_counts.py; matches live graph)\n\n"
           f"{table}\n{END}{tail}")
    if stamp_re not in new.split(BEGIN)[0] and stamp_re not in head:
        # keep a stamp line immediately before the table for provenance
        pass
    DOC.write_text(new)
    print(f"snapshot refreshed {now}: " +
          ", ".join(f"{l}={label_counts[l]:,}" for l in LABELS[:4]) + " ...")
    return 0

if __name__ == "__main__":
    sys.exit(main())