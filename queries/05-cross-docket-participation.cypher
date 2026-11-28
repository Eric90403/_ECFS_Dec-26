// Cross-docket participation: filers active in >= 3 dockets
MATCH (x:Filer)<-[:FILED_BY]-(f:Filing {kind:'standard'})-[:FILED_IN]->(p:Proceeding)
WITH x, count(DISTINCT p) AS dockets, collect(DISTINCT p.bureau_id)[..10] AS sample
WHERE dockets >= 3
RETURN x.canonical_name AS filer, dockets, sample ORDER BY dockets DESC LIMIT 30
