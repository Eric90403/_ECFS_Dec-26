// Docket position landscape by issue/stance.
// Param: $docket, e.g. '25-110'.
MATCH (i:Issue {docket: $docket})
OPTIONAL MATCH (p:Position)-[:ON_ISSUE]->(i)
OPTIONAL MATCH (p)<-[:HAS_POSITION]-(f:Filing)-[:FILED_BY]->(filer:Filer)
RETURN i.issue_id AS issue_id, i.name AS issue, p.stance AS stance,
       count(DISTINCT p) AS positions,
       count(DISTINCT filer) AS filers
ORDER BY i.issue_id, stance;