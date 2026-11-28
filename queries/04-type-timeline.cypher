// Filing type timeline per docket
MATCH (p:Proceeding {bureau_id:$docket})<-[:FILED_IN]-(f:Filing)
RETURN f.type AS type, f.date_received AS date, count(*) AS c
ORDER BY date
