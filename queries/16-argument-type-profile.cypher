// Argument-type profile: which reasoning and evidence types appear per issue.
// Param: $docket.
MATCH (i:Issue {docket: $docket})<-[:ON_ISSUE]-(:Position)-[:HAS_ARGUMENT]->(a:Argument)
RETURN i.issue_id AS issue_id, i.name AS issue, a.arg_type AS arg_type,
       count(DISTINCT a) AS arguments,
       count(DISTINCT a.doc_id) AS filings
ORDER BY i.issue_id, arguments DESC;