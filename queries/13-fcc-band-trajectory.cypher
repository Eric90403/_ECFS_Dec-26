// Longitudinal FCC Band Licensing-Philosophy Trajectory (North Star Benchmark, D76)
// Answers: "How has the FCC's stance on Sub-1 GHz (or UHF 470-608 MHz) changed?"
// Params: $macro_or_band_id (e.g. 'sub-1ghz' or 'uhf-tv-470-608'), $since (e.g. '2016-01-01')
MATCH (root:SpectrumBand {band_id: $macro_or_band_id})
OPTIONAL MATCH (root)-[:BROADER_THAN*1..2]->(child:SpectrumBand)
WITH root, collect(DISTINCT child) AS children
WITH children + [root] AS bands
UNWIND bands AS b
MATCH (d:Document)-[tb:TOUCHES_BAND]->(b)
WHERE d.date >= $since
  AND d.fcc_doc_type IN ['R&O', 'NPRM', 'FNPRM', 'NOI', 'MO&O / Recon']
OPTIONAL MATCH (d)-[sp:SIGNALS_PHILOSOPHY]->(lp:LicensingPhilosophy)
OPTIONAL MATCH (d)-[:IN_PROCEEDING]->(pr:Proceeding)
RETURN d.date AS date,
       d.fcc_doc_type AS fcc_doc_type,
       d.citation AS citation,
       d.title AS title,
       b.band_id AS band_id,
       tb.evidence_span AS band_evidence,
       d.amends_allocation_table AS amends_2_106,
       collect(DISTINCT lp.preferred_label) AS philosophy_signals,
       collect(DISTINCT pr.bureau_id) AS dockets
ORDER BY d.date ASC;
