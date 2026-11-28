// Campaign vs standard split for a docket
MATCH (p:Proceeding {bureau_id:$docket})<-[:FILED_IN]-(f:Filing)
WITH p, count(CASE WHEN f.kind='express' THEN 1 END) AS express,
     count(CASE WHEN f.kind='standard' THEN 1 END) AS standard
OPTIONAL MATCH (c:Campaign)-[:SUBMITTED_IN]->(p)
RETURN p.bureau_id AS docket, express, standard, count(c) AS campaigns,
       sum(coalesce(c.count,0)) AS campaign_members
