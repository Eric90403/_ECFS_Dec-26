"""Campaign aggregation (plan task 6).

Express filings sharing (docket, text_hash) with group size >= threshold
become a Campaign node keyed `docket|text_hash`, SUBMITTED_IN the proceeding.
Sub-threshold express stay individual Filings (they keep text_hash, so
re-grouping is pure Cypher when the threshold changes).

Idempotent: recompute DETACHES existing campaigns first (they are derived,
not cached data). Threshold from lib/config.py, overridable per docket via
CAMPAIGN_THRESHOLDS.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import config
from lib.graph import run

CAMPAIGN_THRESHOLDS: dict[str, int] = {}  # per-docket overrides

def compute(docket: str | None = None) -> dict:
    match = "MATCH (p:Proceeding)<-[:FILED_IN]-(f:Filing {kind:'express'}) " \
            "WHERE f.text_hash IS NOT NULL"
    if docket:
        match += f" AND p.bureau_id = '{docket}'"
    run("MATCH (c:Campaign) DETACH DELETE c")
    threshold = config.CAMPAIGN_TEXT_THRESHOLD_DEFAULT
    if docket and docket in CAMPAIGN_THRESHOLDS:
        threshold = CAMPAIGN_THRESHOLDS[docket]
    q = f"""
    {match}
    WITH p, f.text_hash AS h, count(*) AS cnt,
         min(f.date_received) AS first, max(f.date_received) AS last,
         collect(f.submission_id)[..2] AS samples
    WHERE cnt >= $th
    MERGE (c:Campaign {{campaign_key: p.bureau_id + '|' + h}})
      SET c.docket = p.bureau_id, c.text_hash = h, c.count = cnt,
          c.first_date = first, c.last_date = last,
          c.sample_ids = samples
    MERGE (c)-[:SUBMITTED_IN]->(p)
    RETURN count(c) AS campaigns, sum(cnt) AS members
    """
    rows = run(q, th=threshold)
    if not rows:
        return {"campaigns": 0, "members": 0}
    out = {"campaigns": rows[0]["campaigns"], "members": rows[0]["members"] or 0}
    # name/cardinality stats per campaign (plan: name/city cardinality fields)
    run("""
    MATCH (c:Campaign)
    MATCH (f:Filing {kind:'express'})-[:FILED_IN]->(p:Proceeding {bureau_id: c.docket})
    WHERE f.text_hash = c.text_hash
    WITH c, count(DISTINCT f.submission_id) AS members,
         size(collect(DISTINCT (coalesce(f.contact_email, 'none')))) AS email_cardinality
    SET c.members_confirmed = members
    """)
    return out

if __name__ == "__main__":
    docket = sys.argv[1] if len(sys.argv) > 1 else None
    print(compute(docket))
