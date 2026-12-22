-- Hand-made fixture builds for the integration test (ONT-10). Not produced by the compiler or
-- the builder: two build schemas with the tables of generated-layout.md 7.3 that the slice
-- template reads, with real keys, and one reader role per build (tokens.md, section 6).
--   b_1111...: the risk build of wall scope eu-m001 with factor exposures
--   b_2222...: its build_identity row names eu-m002, so a slot told "eu-m001" must refuse it
-- TEST passwords only.

DO $$
DECLARE
  s text;
BEGIN
  FOREACH s IN ARRAY ARRAY['b_11111111111111111111111111111111', 'b_22222222222222222222222222222222'] LOOP
    EXECUTE format('CREATE SCHEMA %I', s);
    EXECUTE format('CREATE TABLE %I.build_identity (build_id text PRIMARY KEY, projection text NOT NULL, wall_scope text NOT NULL, region text NOT NULL)', s);
    EXECUTE format('CREATE TABLE %I.n_portfolio (id text PRIMARY KEY, name text NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date)', s);
    EXECUTE format('CREATE TABLE %I.n_risk_factor (id text PRIMARY KEY, name text NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date)', s);
    EXECUTE format('CREATE TABLE %I.n_factor_exposure (id text PRIMARY KEY, exposure_value numeric NOT NULL, previous_exposure_value numeric, weekly_change numeric, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date)', s);
    EXECUTE format('CREATE TABLE %1$I.e_exposure_of (src_id text NOT NULL REFERENCES %1$I.n_factor_exposure (id), dst_id text NOT NULL REFERENCES %1$I.n_portfolio (id), weight double precision NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date, PRIMARY KEY (src_id, dst_id))', s);
    EXECUTE format('CREATE TABLE %1$I.e_to_factor (src_id text NOT NULL REFERENCES %1$I.n_factor_exposure (id), dst_id text NOT NULL REFERENCES %1$I.n_risk_factor (id), weight double precision NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date, PRIMARY KEY (src_id, dst_id))', s);
    EXECUTE format('CREATE ROLE %I LOGIN CONNECTION LIMIT 8 PASSWORD %L', 'r_' || substr(s, 3), 'test-reader-' || substr(s, 3, 8) || '-password');
    EXECUTE format('GRANT CONNECT ON DATABASE serving TO %I', 'r_' || substr(s, 3));
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', s, 'r_' || substr(s, 3));
    EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO %I', s, 'r_' || substr(s, 3));
    EXECUTE format('ALTER ROLE %I SET search_path = %I', 'r_' || substr(s, 3), s);
  END LOOP;
END $$;

REVOKE ALL ON DATABASE serving FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

SET search_path = b_11111111111111111111111111111111;
INSERT INTO build_identity VALUES ('b_11111111111111111111111111111111', 'risk', 'eu-m001', 'EU');
INSERT INTO n_portfolio VALUES
  ('PRT-EU-M001', 'Mandate M-EU-001 portfolio', 'fixture', '2026-12-01', '2026-12-18T06:00:00Z', NULL),
  ('PRT-EU-M009', 'Another portfolio', 'fixture', '2026-12-01', '2026-12-18T06:00:00Z', NULL);
INSERT INTO n_risk_factor VALUES
  ('FAC-MKT', 'Market', 'fixture', '2026-01-01', '2026-12-18T06:00:00Z', NULL),
  ('FAC-SIZE', 'Size', 'fixture', '2026-01-01', '2026-12-18T06:00:00Z', NULL),
  ('FAC-VAL', 'Value', 'fixture', '2026-01-01', '2026-12-18T06:00:00Z', NULL),
  ('FAC-MOM', 'Momentum', 'fixture', '2026-01-01', '2026-12-18T06:00:00Z', NULL);
INSERT INTO n_factor_exposure VALUES
  ('FEX-PRT-EU-M001-FAC-MKT',  1.0420, 0.9220,  0.1200, 'fixture', '2026-12-18', '2026-12-18T06:00:00Z', NULL),
  ('FEX-PRT-EU-M001-FAC-SIZE', -0.2100, 0.0900, -0.3000, 'fixture', '2026-12-18', '2026-12-18T06:00:00Z', NULL),
  ('FEX-PRT-EU-M001-FAC-VAL',  0.3500, 0.3000,  0.0500, 'fixture', '2026-12-18', '2026-12-18T06:00:00Z', '2026-12-31'),
  ('FEX-PRT-EU-M001-FAC-MOM',  0.1500, NULL,    NULL,   'fixture', '2026-12-18', '2026-12-18T06:00:00Z', NULL),
  ('FEX-PRT-EU-M009-FAC-MKT',  0.9000, 0.1000,  0.8000, 'fixture', '2026-12-18', '2026-12-18T06:00:00Z', NULL);
INSERT INTO e_exposure_of (src_id, dst_id, weight, source, valid_from, known_at)
  SELECT id, substr(id, 5, 11), 1.0, 'fixture', '2026-12-18', '2026-12-18T06:00:00Z' FROM n_factor_exposure;
INSERT INTO e_to_factor (src_id, dst_id, weight, source, valid_from, known_at)
  SELECT id, substr(id, 17), 1.0, 'fixture', '2026-12-18', '2026-12-18T06:00:00Z' FROM n_factor_exposure;

SET search_path = b_22222222222222222222222222222222;
INSERT INTO build_identity VALUES ('b_22222222222222222222222222222222', 'risk', 'eu-m002', 'EU');
