// Top standard filers per docket (provenance: FILED_BY edges keep raw names)
MATCH (p:Proceeding)<-[:FILED_IN]-(f:Filing {kind:'standard'})-[:FILED_BY]->(x:Filer)
WHERE p.bureau_id = $docket
RETURN x.canonical_name AS filer, count(f) AS filings
ORDER BY filings DESC LIMIT 20
