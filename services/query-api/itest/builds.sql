-- Hand-made fixture build for the query API's compose test (not made by the builder): the
-- risk build of wall scope eu-m001 with the planted factor exposures of demo-world.md 7.3,
-- in the table layout the fixture mapping of the Ontop slot reads
-- (services/ontop-supervisor/itest/fixture/mapping.obda), plus source_stamp (data-model.md 3).
-- It holds no row of mandate M-EU-002. TEST password only.

CREATE SCHEMA b_11111111111111111111111111111111;
SET search_path = b_11111111111111111111111111111111;

CREATE TABLE build_identity (build_id text PRIMARY KEY, projection text NOT NULL, wall_scope text NOT NULL, region text NOT NULL);
CREATE TABLE n_portfolio (id text PRIMARY KEY, name text NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date);
CREATE TABLE n_risk_factor (id text PRIMARY KEY, name text NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date);
CREATE TABLE n_factor_exposure (id text PRIMARY KEY, exposure_value numeric NOT NULL, previous_exposure_value numeric, weekly_change numeric, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date);
CREATE TABLE e_exposure_of (src_id text NOT NULL REFERENCES n_factor_exposure (id), dst_id text NOT NULL REFERENCES n_portfolio (id), weight double precision NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date, PRIMARY KEY (src_id, dst_id));
CREATE TABLE e_to_factor (src_id text NOT NULL REFERENCES n_factor_exposure (id), dst_id text NOT NULL REFERENCES n_risk_factor (id), weight double precision NOT NULL, source text NOT NULL, valid_from date NOT NULL, known_at timestamptz NOT NULL, valid_to date, PRIMARY KEY (src_id, dst_id));
CREATE TABLE source_stamp (data_product text PRIMARY KEY, owner text NOT NULL, quality_score numeric(4,3), freshness_target_seconds integer NOT NULL, last_loaded_at timestamptz, freshness_ok boolean NOT NULL, synthetic boolean NOT NULL, records_availability boolean NOT NULL);

INSERT INTO build_identity VALUES ('b_11111111111111111111111111111111', 'risk', 'eu-m001', 'EU');
INSERT INTO source_stamp VALUES
  ('derived.factor_exposures', 'risk-data', 1.000, 604800, '2026-12-18T06:00:00Z', true, true, true),
  ('internal.mandates', 'mandate-office', 1.000, 604800, '2026-12-18T06:00:00Z', true, true, true),
  ('reference.risk_factors', 'reference-data', 1.000, 604800, '2026-12-18T06:00:00Z', true, true, true);
INSERT INTO n_portfolio VALUES
  ('PRT-EU-M001', 'Mandate M-EU-001 portfolio', 'internal.mandates', '2026-01-01', '2026-12-18T06:00:00Z', NULL);
INSERT INTO n_risk_factor (id, name, source, valid_from, known_at)
  SELECT 'FAC-' || code, 'Stand-in ' || label || ' Factor', 'reference.risk_factors', '2026-01-01', '2026-12-18T06:00:00Z'
  FROM (VALUES ('VALUE', 'Value'), ('MOMENTUM', 'Momentum'), ('SIZE', 'Size'), ('QUALITY', 'Quality'),
               ('LOWVOL', 'Low Volatility'), ('GROWTH', 'Growth'), ('CARRY', 'Carry'), ('TERM', 'Term')) AS f (code, label);
INSERT INTO n_factor_exposure (id, exposure_value, previous_exposure_value, weekly_change, source, valid_from, known_at)
  SELECT 'FEX-PRT-EU-M001-FAC-' || code, now_v, prev_v, change_v, 'derived.factor_exposures', '2026-12-18', '2026-12-18T06:00:00Z'
  FROM (VALUES ('MOMENTUM', -0.31, -0.19, -0.12), ('SIZE', 0.18, 0.10, 0.08), ('VALUE', 0.42, 0.37, 0.05),
               ('GROWTH', 0.09, 0.13, -0.04), ('QUALITY', 0.07, 0.04, 0.03), ('LOWVOL', -0.05, -0.03, -0.02),
               ('CARRY', 0.03, 0.02, 0.01), ('TERM', -0.02, -0.02, 0.00)) AS e (code, now_v, prev_v, change_v);
INSERT INTO e_exposure_of (src_id, dst_id, weight, source, valid_from, known_at)
  SELECT id, 'PRT-EU-M001', 1.0, source, valid_from, known_at FROM n_factor_exposure;
INSERT INTO e_to_factor (src_id, dst_id, weight, source, valid_from, known_at)
  SELECT id, substr(id, 17), 1.0, source, valid_from, known_at FROM n_factor_exposure;

-- The build's reader role (tokens.md, section 6).
RESET search_path;
CREATE ROLE r_11111111111111111111111111111111 LOGIN CONNECTION LIMIT 8 PASSWORD 'test-reader-11111111-password';
GRANT CONNECT ON DATABASE serving TO r_11111111111111111111111111111111;
GRANT USAGE ON SCHEMA b_11111111111111111111111111111111 TO r_11111111111111111111111111111111;
GRANT SELECT ON ALL TABLES IN SCHEMA b_11111111111111111111111111111111 TO r_11111111111111111111111111111111;
ALTER ROLE r_11111111111111111111111111111111 SET search_path = b_11111111111111111111111111111111;
ALTER ROLE r_11111111111111111111111111111111 SET default_transaction_read_only = on;
REVOKE ALL ON DATABASE serving FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
