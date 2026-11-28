// Rulemaking -> dockets -> document chain (research API /rulemaking/{key}/dossier backing query)
MATCH (r:Rulemaking {key:$key})
OPTIONAL MATCH (r)-[:COMPRISES]->(p:Proceeding)
OPTIONAL MATCH (r)-[:ESTABLISHED_BY]->(d:Document)
RETURN r.key, r.rin, collect(DISTINCT p.bureau_id) AS dockets,
       collect(DISTINCT d.fr_document_number) AS fr_docs
