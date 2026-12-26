// Number of instruments in this view. A total of the view: it stays in its
// cell. The grouping key makes an empty view give no row.
MATCH (instrument:Instrument)
WITH 'view' AS counted_in, instrument
RETURN counted_in, count(DISTINCT instrument) AS instrument_count, count(DISTINCT instrument) AS group_size
ORDER BY counted_in
