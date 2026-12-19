// Curated Topic crosswalk: topic -> mapped issues -> positions -> filings/filers.
// Params: $topic_id (e.g. 'affiliate-network-relationship')
// Includes descendant topics via BROADER_THAN (parent -> child).
MATCH (root:Topic {topic_id: $topic_id})
OPTIONAL MATCH (root)-[:BROADER_THAN*1..2]->(desc:Topic)
WITH root, collect(DISTINCT desc) AS descs
WITH [root] + descs AS topics
UNWIND topics AS t
MATCH (i:Issue)-[m:MAPS_TO_TOPIC]->(t)
OPTIONAL MATCH (p:Position)-[:ON_ISSUE]->(i)
OPTIONAL MATCH (f:Filing)-[:HAS_POSITION]->(p)
OPTIONAL MATCH (f)-[:FILED_BY]->(filer:Filer)
RETURN t.topic_id AS topic_id,
       i.docket AS docket,
       i.issue_id AS issue_id,
       i.name AS issue,
       m.match AS match,
       m.primary AS primary,
       m.confidence AS confidence,
       m.rationale AS rationale,
       count(DISTINCT p) AS positions,
       collect(DISTINCT p.stance) AS stances,
       collect(DISTINCT filer.canonical_name) AS filers
ORDER BY docket, issue_id, topic_id;
