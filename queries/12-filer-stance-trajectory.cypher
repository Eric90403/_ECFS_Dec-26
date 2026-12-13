// Longitudinal Filer Stance Trajectory (North Star Axis 2, D76)
// Follows a Filer + its corporate predecessors (SUCCEEDED_BY) + its joint
// coalitions (JOINT_MEMBER) across filing dates and docket stages to detect
// stance flips or softening.
// Params: $norm_key (e.g. 'T MOBILE', 'AT AND T', 'NEXSTAR BROADCASTING')
MATCH (target:Filer {norm_key: $norm_key})
OPTIONAL MATCH (pred:Filer)-[:SUCCEEDED_BY*1..3]->(target)
WITH target, collect(DISTINCT pred) AS preds
WITH preds + [target] AS lineage
UNWIND lineage AS party
OPTIONAL MATCH (coal:Filer)-[:JOINT_MEMBER]->(party)
WITH collect(DISTINCT party) AS parties, collect(DISTINCT coal) AS coals
WITH parties + coals AS all_entities
UNWIND all_entities AS entity
MATCH (entity)-[:TAKES_POSITION]->(pos:Position)-[:ON_ISSUE]->(iss:Issue)
MATCH (fl:Filing)-[:HAS_POSITION]->(pos)
OPTIONAL MATCH (fl)-[:FILED_IN]->(pr:Proceeding)
RETURN entity.canonical_name AS filer,
       fl.date_submission AS date_submission,
       fl.type AS filing_stage,
       fl.submission_id AS submission_id,
       collect(DISTINCT pr.bureau_id) AS dockets,
       iss.issue_id AS issue_id,
       iss.name AS issue_name,
       pos.stance AS stance,
       pos.recommendation_text AS recommendation
ORDER BY fl.date_submission ASC, iss.issue_id ASC;
