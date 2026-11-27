-- AFF4-L Coverage Lab: Supabase setup, step 1 of 5 (docs/operations/deployment.md).
--
-- The lab's own database role. Run once as the `postgres` role in the Supabase
-- SQL editor, or with psql through the session pooler (port 5432). Safe to run
-- again.
--
-- No password is set here, so none ends up in the SQL editor's history: set it
-- afterwards from psql with `\password coverage_app` (prompted, sent hashed).
--
-- The role gets LOGIN and nothing else: it is not a superuser, cannot create
-- databases or roles, does not bypass row level security and does not inherit
-- other roles' privileges. Step 2 gives it its schema.

-- The attributes are spelled out on CREATE ROLE only: Supabase's `postgres` is
-- not a superuser, and PostgreSQL lets only superusers name SUPERUSER,
-- REPLICATION or BYPASSRLS in ALTER ROLE, even to keep them off. Step 5
-- checks the attributes of an existing role.
do $$
begin
  if not exists (select 1 from pg_catalog.pg_roles where rolname = 'coverage_app') then
    create role coverage_app with login noinherit nosuperuser nocreatedb nocreaterole
      noreplication nobypassrls;
  end if;
end
$$;

-- Function instances, migrations and the backup job together stay far below this.
alter role coverage_app with login connection limit 40;
