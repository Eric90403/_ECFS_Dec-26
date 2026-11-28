// Rule section amendment chain: eCFR history joined to FR cites
MATCH (rs:RuleSection {ecfr_id:$section})-[e:AMENDED_BY]->(d:Document)
RETURN d.date AS date, d.citation AS fr_cite, d.fr_document_number AS fr_doc
ORDER BY date
