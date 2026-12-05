// Filer positions across dockets (member-aware through aliases is future work).
// Param: $norm_key, e.g. 'NEXTNAV'.
MATCH (filer:Filer {norm_key: $norm_key})-[:TAKES_POSITION]->(p:Position)
      -[:ON_ISSUE]->(i:Issue)
OPTIONAL MATCH (p)-[:PROPOSES]->(r:Recommendation)
RETURN i.docket AS docket, i.issue_id AS issue_id, i.name AS issue,
       p.stance AS stance, p.recommendation_text AS recommendation,
       r.rec_id AS canonical_recommendation, p.confidence AS confidence
ORDER BY i.docket, i.issue_id;