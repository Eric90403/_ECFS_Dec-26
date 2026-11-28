// ER review queue: open REVIEW_PAIR edges awaiting human decision
MATCH (a:Filer)-[r:REVIEW_PAIR {status:'open'}]->(b:Filer)
RETURN a.canonical_name AS a, b.canonical_name AS b, r.score AS score
ORDER BY score DESC
