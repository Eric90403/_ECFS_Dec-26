// Bureau workload: filings per administering bureau (source-tagged edges)
MATCH (p:Proceeding)<-[:FILED_IN]-(f:Filing)
RETURN p.bureau_id AS docket, count(f) AS filings ORDER BY filings DESC LIMIT 25
