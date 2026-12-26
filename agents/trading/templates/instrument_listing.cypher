// The venues one instrument is listed on. The Cypher form of
// instrument_listing.rq: the link node of the .rq is the relationship
// itself, named link, which provenance_of names; the currency is optional.
MATCH (instrument:Instrument {id: $instrument})-[link:LISTED_ON]->(venue:Venue)
WHERE instrument.name IS NOT NULL
  AND venue.name IS NOT NULL
RETURN instrument.id AS instrument, instrument.name AS instrument_name, instrument.currency AS currency,
       venue.id AS venue, venue.name AS venue_name
ORDER BY venue
