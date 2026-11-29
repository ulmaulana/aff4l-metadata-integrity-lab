-- AFF4-L Coverage Lab: Supabase setup, step 2 of 5 (docs/operations/deployment.md).
--
-- The `coverage` schema, owned by the lab role, closed to everyone else. Run
-- as `postgres` in the SQL editor after step 1. Safe to run again; run it
-- again after restoring a dump into a new project (the restore recreates the
-- schema and this re-applies the privileges).
--
-- Supabase's `anon`, `authenticated` and `service_role` get no access, and the
-- schema must also stay out of the Data API's exposed schemas (a dashboard
-- setting; see the runbook).

-- CREATE SCHEMA ... AUTHORIZATION and ALTER DEFAULT PRIVILEGES FOR ROLE need
-- the caller to be a member of the owner role. postgres created coverage_app
-- and holds ADMIN OPTION on it, so it grants itself membership for the
-- duration of this script.
grant coverage_app to postgres;

create schema if not exists coverage authorization coverage_app;
alter schema coverage owner to coverage_app;

revoke all on schema coverage from public;
revoke all on schema coverage from anon, authenticated, service_role;

-- Functions are executable by PUBLIC by default; Procrastinate creates some in
-- this schema. Without USAGE on the schema nobody else can reach them anyway;
-- this removes the defaults as well.
alter default privileges for role coverage_app revoke execute on functions from public;
alter default privileges for role coverage_app in schema coverage revoke all on tables from public;
alter default privileges for role coverage_app in schema coverage revoke all on sequences from public;

-- The api also sets search_path in the connection's startup options. If the
-- pooler does not pass those through, this role default keeps queries in the
-- lab's schema instead of failing (PRD section 12).
alter role coverage_app set search_path = coverage;

revoke coverage_app from postgres;
