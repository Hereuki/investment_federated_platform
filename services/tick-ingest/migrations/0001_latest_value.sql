-- live-db: the latest-value table, its barriers and its rights (data-model.md, section 4;
-- api/stream.md, 6.4 and 7). Applied by tick-ingest as live_owner, lock key 7811.
--
-- Besides section 4, the database checks the tags itself, as record-db does for ts.tick
-- (data-model.md 2.4), so a faulty writer cannot store a row the reader would show wrongly:
--   live.wall   the walls of this cell; live.cell  this cell's region. Both are filled by
--               tick-ingest as live_owner at every start; live_writer can only read neither.
--   live.enforce_tags()  BEFORE INSERT OR UPDATE: walls not null, sorted, unique, every wall in
--               live.wall; residency is this cell's region; source is market.ticks.
--   live.keep_newest()   BEFORE UPDATE: a row is replaced only by a later (ts, seq); an older
--               one leaves the row as it is (the upsert's WHERE says the same).

CREATE TABLE live.wall (
  wall_id text PRIMARY KEY
);

CREATE TABLE live.cell (
  one    boolean PRIMARY KEY DEFAULT true CHECK (one),
  region text NOT NULL CHECK (region IN ('EU', 'US'))
);

CREATE TABLE live.latest_value (
  series_id     text          PRIMARY KEY,
  subject_class text          NOT NULL,
  subject_id    text          NOT NULL,
  kind          text          NOT NULL CHECK (kind IN ('trade_price', 'mandate_mark')),
  value         numeric(20,8) NOT NULL,
  unit          text,
  ts            timestamptz   NOT NULL,
  seq           bigint        NOT NULL,
  known_at      timestamptz   NOT NULL,
  walls         text[]        NOT NULL CHECK (array_position(walls, NULL) IS NULL),
  residency     text          NOT NULL,
  source        text          NOT NULL,
  updated_at    timestamptz   NOT NULL DEFAULT now()
);

CREATE FUNCTION live.enforce_tags() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  w text;
BEGIN
  IF NEW.walls IS NULL THEN
    RAISE EXCEPTION 'ifp:missing_wall_tag' USING ERRCODE = '23502';
  END IF;
  IF NEW.walls IS DISTINCT FROM ARRAY(SELECT DISTINCT x FROM unnest(NEW.walls) AS x ORDER BY x) THEN
    RAISE EXCEPTION 'ifp:walls_not_canonical' USING ERRCODE = '23514';
  END IF;
  FOREACH w IN ARRAY NEW.walls LOOP
    IF w IS NULL OR NOT EXISTS (SELECT 1 FROM live.wall WHERE wall_id = w) THEN
      RAISE EXCEPTION 'ifp:unknown_wall' USING ERRCODE = '23514';
    END IF;
  END LOOP;
  IF NEW.residency IS DISTINCT FROM (SELECT region FROM live.cell) THEN
    RAISE EXCEPTION 'ifp:wrong_residency' USING ERRCODE = '23514';
  END IF;
  IF NEW.source IS DISTINCT FROM 'market.ticks' THEN
    RAISE EXCEPTION 'ifp:unknown_source' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$$;

CREATE FUNCTION live.keep_newest() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (NEW.ts, NEW.seq) <= (OLD.ts, OLD.seq) THEN
    RETURN NULL;  -- an older or equal tick never replaces the stored one
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION live.enforce_tags() FROM PUBLIC;
REVOKE ALL ON FUNCTION live.keep_newest() FROM PUBLIC;

CREATE TRIGGER latest_value_tags BEFORE INSERT OR UPDATE ON live.latest_value
  FOR EACH ROW EXECUTE FUNCTION live.enforce_tags();
CREATE TRIGGER latest_value_newest BEFORE UPDATE ON live.latest_value
  FOR EACH ROW EXECUTE FUNCTION live.keep_newest();

ALTER TABLE live.latest_value ENABLE ROW LEVEL SECURITY;
ALTER TABLE live.latest_value FORCE ROW LEVEL SECURITY;
CREATE POLICY w ON live.latest_value FOR ALL TO live_writer USING (true) WITH CHECK (true);
CREATE POLICY r ON live.latest_value FOR SELECT TO live_reader
  USING (walls <@ current_setting('ifp.walls', true)::text[]);

REVOKE ALL ON SCHEMA live FROM PUBLIC;
GRANT USAGE ON SCHEMA live TO live_writer, live_reader;
GRANT SELECT, INSERT, UPDATE ON live.latest_value TO live_writer;
GRANT SELECT ON live.latest_value TO live_reader;
