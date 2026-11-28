// Shared-counsel edges: two filers represented by the same law firm
MATCH (a:Filer)<-[:REPRESENTED_BY]-(:Filing {kind:'standard'})-[:REPRESENTED_BY]->(lf:Filer {kind:'law_firm'})-[:REPRESENTED_BY]-(:Filing {kind:'standard'})-[:REPRESENTED_BY]->(b:Filer)
WHERE a <> b
RETURN a.canonical_name AS a, b.canonical_name AS b, lf.canonical_name AS law_firm, count(*) AS c
ORDER BY c DESC LIMIT 50
