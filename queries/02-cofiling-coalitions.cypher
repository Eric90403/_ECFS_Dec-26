// Structural co-filing community (v1; funding attribution is v2)
CALL gds.graph.project('cofiling_all',
  ['Filer'], {FILED_BY: {orientation:'REVERSE'}})
YIELD graphName
