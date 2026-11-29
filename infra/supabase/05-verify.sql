-- AFF4-L Coverage Lab: Supabase setup, step 5 of 5 (docs/operations/deployment.md).
--
-- Read-only checks of steps 1 to 4. Run as `postgres` in the SQL editor and
-- compare each result with the expectation in its comment. Prints no secret.

-- 1. The schema belongs to the lab role.            Expect: coverage | coverage_app
select nspname as schema, pg_catalog.pg_get_userbyid(nspowner) as owner
from pg_catalog.pg_namespace
where nspname = 'coverage';

-- 2. The lab role holds no extra powers.            Expect: f f f f f f
select rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, rolinherit
from pg_catalog.pg_roles
where rolname = 'coverage_app';

-- 2b. postgres keeps only the ADMIN grant PostgreSQL gives the role's creator
--     (no inherit, no set): it cannot act with the lab role's privileges.
--                                                   Expect: postgres | t | f | f
select m.rolname as member, a.admin_option, a.inherit_option, a.set_option
from pg_catalog.pg_auth_members a
join pg_catalog.pg_roles r on r.oid = a.roleid
join pg_catalog.pg_roles m on m.oid = a.member
where r.rolname = 'coverage_app';

-- 2c. The lab role's default search path is the lab schema.
--                                                   Expect: {search_path=coverage}
select rolconfig
from pg_catalog.pg_roles
where rolname = 'coverage_app';

-- 3. The Data API roles cannot reach the schema.    Expect: f for every row
select r.role, pg_catalog.has_schema_privilege(r.role, 'coverage', 'USAGE') as has_usage
from (values ('anon'), ('authenticated'), ('service_role'), ('public')) as r(role)
where r.role = 'public' or exists (select 1 from pg_catalog.pg_roles where rolname = r.role);

-- 4. The bucket is private with the 25 MiB limit.   Expect: containers | f | 26214400
select id, public, file_size_limit
from storage.buckets
where id = 'containers';

-- 5. No storage policy opens the bucket.            Expect: no rows
select policyname, roles, cmd
from pg_catalog.pg_policies
where schemaname = 'storage'
  and tablename = 'objects'
  and (coalesce(qual, '') like '%containers%' or coalesce(with_check, '') like '%containers%');

-- 6. Both schedules exist and are active.           Expect: two rows, active = t
select jobname, schedule, active
from cron.job
where jobname in ('coverage-process', 'coverage-maintenance')
order by jobname;

-- 7. The job text holds no secret value.             Expect: 0
select count(*) as jobs_with_secret_text
from cron.job, vault.decrypted_secrets s
where cron.job.jobname like 'coverage-%'
  and s.name = 'coverage_internal_secret'
  and position(s.decrypted_secret in cron.job.command) > 0;

-- 8. Recent runs and responses (after a few minutes). Expect: succeeded / 200
select j.jobname, d.status, d.start_time
from cron.job_run_details d
join cron.job j using (jobid)
where j.jobname like 'coverage-%'
order by d.start_time desc
limit 10;

select id, status_code, created
from net._http_response
order by created desc
limit 10;
