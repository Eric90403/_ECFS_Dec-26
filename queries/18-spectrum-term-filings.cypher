// Spectrum term filings: certified term (and descendants) -> Filing mention evidence.
// Params: $term_ids (list of band_id), $since 'YYYY-MM-DD', $until 'YYYY-MM-DD',
//         $include_metadata boolean (false excludes method='metadata_mention').
MATCH (f:Filing)-[r:MENTIONS_SPECTRUM_TERM]->(b:SpectrumBand)
WHERE b.band_id IN $term_ids
  AND ($include_metadata OR r.method <> 'metadata_mention')
  AND f.kind = 'standard'
  AND f.date_received IS NOT NULL
  AND substring(f.date_received, 0, 10) >= $since
  AND substring(f.date_received, 0, 10) <= $until
OPTIONAL MATCH (f)-[:FILED_IN]->(p:Proceeding)
OPTIONAL MATCH (f)-[:FILED_BY]->(x:Filer)
WITH f, r, b,
     collect(DISTINCT p.bureau_id) AS dockets,
     collect(DISTINCT x.canonical_name) AS filers
RETURN f.submission_id AS submission_id,
       f.type AS filing_type,
       f.date_received AS date_received,
       f.is_staff_upload AS is_staff_upload,
       f.description AS description,
       dockets,
       filers,
       r.mention_id AS mention_id,
       r.docket AS source_docket,
       b.band_id AS term_id,
       b.preferred_label AS preferred_label,
       r.method AS method,
       r.matched_text AS matched_text,
       r.evidence_span AS evidence_span,
       r.chunk_id AS chunk_id,
       r.page AS page,
       r.confidence AS confidence,
       r.review_status AS review_status,
       r.extractor_version AS extractor_version
ORDER BY date_received, submission_id, term_id, chunk_id, mention_id;
