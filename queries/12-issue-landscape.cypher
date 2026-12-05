// Issue landscape: stance counts, filers, and canonical recommendations.
// Param: $issue_id, e.g. '25-110:I04'.
MATCH (i:Issue {issue_id: $issue_id})
OPTIONAL MATCH (p:Position)-[:ON_ISSUE]->(i)
OPTIONAL MATCH (f:Filing)-[:HAS_POSITION]->(p)
OPTIONAL MATCH (f)-[:FILED_BY]->(filer:Filer)
WITH i, p, collect(DISTINCT filer.canonical_name) AS filers
RETURN i.issue_id AS issue_id, i.name AS issue, p.stance AS stance,
       count(p) AS positions, filers
ORDER BY stance;