-- serving-db-<cell>: the three role-managing functions. data-model.md, section 3.2.
-- All three are SECURITY DEFINER, owned by build_admin (a role that cannot sign in),
-- and may be executed by "builder" only. Each checks the build id.
--
-- "Copied, then locked": after ctl.lock_build nobody who can sign in can change
-- the build. The builder has no right left on it; the reader can only SELECT.

\connect serving

-- ---------------------------------------------------------------------------
-- ctl.lock_build
-- ---------------------------------------------------------------------------
CREATE FUNCTION ctl.lock_build(p_build_id text, p_password text) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  v_reader  text;
  v_owner   name;
  v_rel     record;
BEGIN
  IF p_build_id IS NULL OR p_build_id !~ '^b_[0-9a-f]{32}$' THEN
    RAISE EXCEPTION 'ifp:build_id_invalid' USING ERRCODE = '22023';
  END IF;
  IF p_password IS NULL OR length(p_password) < 20 THEN
    RAISE EXCEPTION 'ifp:password_too_short' USING ERRCODE = '22023';
  END IF;
  v_reader := 'r_' || substr(p_build_id, 3);

  SELECT r.rolname INTO v_owner
    FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner
   WHERE n.nspname = p_build_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'ifp:build_not_found' USING ERRCODE = '3F000';
  END IF;
  IF v_owner = 'build_owner' THEN
    RAISE EXCEPTION 'ifp:build_already_locked' USING ERRCODE = '55000';
  END IF;
  IF v_owner <> 'builder' THEN
    RAISE EXCEPTION 'ifp:build_not_owned_by_builder' USING ERRCODE = '42501';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_reader) THEN
    RAISE EXCEPTION 'ifp:reader_already_exists' USING ERRCODE = '42710';
  END IF;

  -- A build holds tables, views and sequences only. Anything that can run code
  -- (a function or procedure) is refused, because it could act after the lock.
  IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
              WHERE n.nspname = p_build_id) THEN
    RAISE EXCEPTION 'ifp:build_holds_functions' USING ERRCODE = '42809';
  END IF;

  -- Hand the schema and everything in it to build_owner.
  EXECUTE format('ALTER SCHEMA %I OWNER TO build_owner', p_build_id);
  FOR v_rel IN
    SELECT c.relname, c.relkind
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = p_build_id
       AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
       -- a sequence that belongs to a column follows its table
       AND NOT (c.relkind = 'S' AND EXISTS (
             SELECT 1 FROM pg_depend d
              WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid
                AND d.deptype IN ('a', 'i')))
     ORDER BY c.relkind = 'S', c.relname
  LOOP
    IF v_rel.relkind = 'S' THEN
      EXECUTE format('ALTER SEQUENCE %I.%I OWNER TO build_owner', p_build_id, v_rel.relname);
    ELSIF v_rel.relkind = 'm' THEN
      EXECUTE format('ALTER MATERIALIZED VIEW %I.%I OWNER TO build_owner', p_build_id, v_rel.relname);
    ELSIF v_rel.relkind = 'v' THEN
      EXECUTE format('ALTER VIEW %I.%I OWNER TO build_owner', p_build_id, v_rel.relname);
    ELSIF v_rel.relkind = 'f' THEN
      EXECUTE format('ALTER FOREIGN TABLE %I.%I OWNER TO build_owner', p_build_id, v_rel.relname);
    ELSE
      EXECUTE format('ALTER TABLE %I.%I OWNER TO build_owner', p_build_id, v_rel.relname);
    END IF;
  END LOOP;

  -- Nothing may be left that somebody else owns.
  IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE n.nspname = p_build_id
                AND c.relowner <> 'build_owner'::regrole) THEN
    RAISE EXCEPTION 'ifp:build_lock_incomplete' USING ERRCODE = '55000';
  END IF;

  -- Take every right away from the builder and from everybody.
  EXECUTE format('REVOKE ALL ON SCHEMA %I FROM PUBLIC, builder', p_build_id);
  EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM PUBLIC, builder', p_build_id);
  EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM PUBLIC, builder', p_build_id);

  -- The build's own reader.
  EXECUTE format('CREATE ROLE %I LOGIN CONNECTION LIMIT 8 PASSWORD %L', v_reader, p_password);
  EXECUTE format('ALTER ROLE %I SET search_path = %I', v_reader, p_build_id);
  EXECUTE format('ALTER ROLE %I SET default_transaction_read_only = on', v_reader);
  EXECUTE format('ALTER ROLE %I SET statement_timeout = %L', v_reader, '30s');
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), v_reader);
  EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', p_build_id, v_reader);
  EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO %I', p_build_id, v_reader);
END;
$$;

-- ---------------------------------------------------------------------------
-- ctl.drop_build
-- ---------------------------------------------------------------------------
CREATE FUNCTION ctl.drop_build(p_build_id text) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  v_reader text;
BEGIN
  IF p_build_id IS NULL OR p_build_id !~ '^b_[0-9a-f]{32}$' THEN
    RAISE EXCEPTION 'ifp:build_id_invalid' USING ERRCODE = '22023';
  END IF;
  v_reader := 'r_' || substr(p_build_id, 3);

  -- Stop new sign-ins of the reader, then end its connections.
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_reader) THEN
    EXECUTE format('ALTER ROLE %I NOLOGIN', v_reader);
    PERFORM pg_terminate_backend(a.pid)
       FROM pg_stat_activity a
      WHERE a.usename = v_reader AND a.pid <> pg_backend_pid();
  END IF;

  EXECUTE format('DROP SCHEMA IF EXISTS %I CASCADE', p_build_id);

  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_reader) THEN
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM %I', current_database(), v_reader);
    EXECUTE format('DROP ROLE %I', v_reader);
  END IF;
END;
$$;

-- ---------------------------------------------------------------------------
-- ctl.list_builds
-- ---------------------------------------------------------------------------
CREATE FUNCTION ctl.list_builds()
RETURNS TABLE (build_id text, locked boolean, reader_exists boolean)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
  SELECT n.nspname::text,
         n.nspowner = 'build_owner'::regrole,
         EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname = 'r_' || substr(n.nspname, 3))
    FROM pg_namespace n
   WHERE n.nspname ~ '^b_[0-9a-f]{32}$'
   ORDER BY n.nspname;
$$;

ALTER FUNCTION ctl.lock_build(text, text) OWNER TO build_admin;
ALTER FUNCTION ctl.drop_build(text)       OWNER TO build_admin;
ALTER FUNCTION ctl.list_builds()          OWNER TO build_admin;

REVOKE ALL ON FUNCTION ctl.lock_build(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION ctl.drop_build(text)       FROM PUBLIC;
REVOKE ALL ON FUNCTION ctl.list_builds()          FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ctl.lock_build(text, text) TO builder;
GRANT EXECUTE ON FUNCTION ctl.drop_build(text)       TO builder;
GRANT EXECUTE ON FUNCTION ctl.list_builds()          TO builder;
