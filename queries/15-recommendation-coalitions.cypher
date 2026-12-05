// Canonical recommendation coalitions: filers asking for the same thing.
// Param: $issue_id. Only recommendations supported by >=2 filers.
MATCH (r:Recommendation)-[:ON_ISSUE]->(i:Issue {issue_id: $issue_id})
MATCH (p:Position)-[:PROPOSES]->(r)
MATCH (f:Filing)-[:HAS_POSITION]->(p)
MATCH (f)-[:FILED_BY]->(filer:Filer)
WITH r, collect(DISTINCT filer.canonical_name) AS filers,
     count(DISTINCT p) AS positions
WHERE size(filers) >= 2
RETURN r.rec_id AS rec_id, r.rec_text AS recommendation,
       filers, positions
ORDER BY size(filers) DESC, positions DESC;