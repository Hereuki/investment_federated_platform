// The number of instruments in this view, as one group (a total, aggregate: true). Look-up
// (kind graph).
MATCH (instrument:Instrument)
RETURN 'view' AS counted_in, count(DISTINCT instrument) AS instrument_count,
       count(DISTINCT instrument) AS group_size
ORDER BY counted_in
