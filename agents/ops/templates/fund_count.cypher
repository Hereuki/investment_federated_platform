// Number of funds in this view. A total of the view: it stays in its cell.
// The Cypher form of fund_count.rq: the grouping key makes an empty view
// give no row, as GROUP BY does there.
MATCH (fund:Fund)
WITH 'view' AS counted_in, fund
RETURN counted_in, count(DISTINCT fund) AS fund_count, count(DISTINCT fund) AS group_size
ORDER BY counted_in
