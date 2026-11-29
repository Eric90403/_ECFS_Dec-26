// D45: member-everywhere profile — solo + coalition (joint) participation.
// "Pick up Microsoft wherever it appears": direct FILED_BY (solo filings)
// UNION filings through coalitions the party is a JOINT_MEMBER of.
// Asymmetry by design: members aggregate their coalitions' filings;
// coalition nodes never absorb members' solo filings.
:param member => 'MICROSOFT'
MATCH (m:Filer {norm_key: $member})
OPTIONAL MATCH (m)<-[jm:JOINT_MEMBER]-(coalition:Filer)
OPTIONAL MATCH (f1:Filing {kind:'standard'})-[:FILED_BY]->(m)
OPTIONAL MATCH (coalition)<-[:FILED_BY]-(f2:Filing {kind:'standard'})
RETURN m.canonical_name AS member,
       collect(DISTINCT f1.submission_id) AS solo_filings,
       [(c IN collect(DISTINCT coalition) WHERE c IS NOT NULL) |
         {coalition: c.canonical_name,
          filings: [(f2)-[:FILED_BY]->(c) | f2.submission_id]}] AS joint,
       count(DISTINCT f1) + count(DISTINCT f2) AS everywhere