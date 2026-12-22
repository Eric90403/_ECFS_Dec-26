// Filer positions across dockets (member-aware via JOINT_MEMBER + SUCCEEDED_BY lineage).
// Param: $norm_key, e.g. 'NEXTNAV'.
MATCH (target:Filer {norm_key: $norm_key})
OPTIONAL MATCH (pred:Filer)-[:SUCCEEDED_BY*1..3]->(target)
WITH target, collect(DISTINCT pred) AS preds
WITH preds + [target] AS lineage
UNWIND lineage AS party
OPTIONAL MATCH (coal:Filer)-[:JOINT_MEMBER]->(party)
WITH collect(DISTINCT party) AS parties, collect(DISTINCT coal) AS coals
WITH parties + coals AS entities
UNWIND entities AS entity
MATCH (entity)-[:TAKES_POSITION]->(p:Position)-[:ON_ISSUE]->(i:Issue)
OPTIONAL MATCH (p)-[:PROPOSES]->(r:Recommendation)
RETURN DISTINCT i.docket AS docket, i.issue_id AS issue_id, i.name AS issue,
       p.stance AS stance, p.recommendation_text AS recommendation,
       r.rec_id AS canonical_recommendation, p.confidence AS confidence,
       entity.norm_key AS held_by
ORDER BY i.docket, i.issue_id;
