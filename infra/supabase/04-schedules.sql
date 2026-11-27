-- AFF4-L Coverage Lab: Supabase setup, step 4 of 5 (docs/operations/deployment.md).
--
-- pg_cron schedules that call the api's internal endpoints through pg_net
-- (ADR 0006):
--   coverage-process      every minute  POST <origin>/api/internal/process
--   coverage-maintenance  hourly        POST <origin>/api/internal/maintenance
--
-- Run as `postgres` in the SQL editor after the first Vercel deployment.
-- Safe to run again: secrets are created only once, jobs are replaced by name.
--
-- BEFORE RUNNING: replace the placeholder origin below with the deployment's
-- origin (https://<project>.vercel.app or the custom domain). The script stops
-- if the placeholder is still there.
--
-- Two Vault secrets hold the values the jobs need:
--   coverage_origin           the origin above (not secret, kept in Vault so the
--                             job text stays the same everywhere)
--   coverage_internal_secret  the X-Coverage-Internal-Secret header value,
--                             generated here inside the database; copy it once
--                             into Vercel as COVERAGE_INTERNAL_SECRET
-- The jobs read both from vault.decrypted_secrets when they run, so the
-- secret never appears in this file, in cron.job or in the SQL editor history.

create extension if not exists pg_cron;
create extension if not exists pg_net with schema extensions;

do $$
declare
  deployment_origin constant text := 'https://YOUR-DEPLOYMENT.vercel.app';
  existing uuid;
begin
  if deployment_origin like '%YOUR-DEPLOYMENT%' or deployment_origin !~ '^https://[^/]+$' then
    raise exception 'Set deployment_origin to the https origin of the Vercel deployment first.';
  end if;

  select id into existing from vault.secrets where name = 'coverage_origin';
  if existing is null then
    perform vault.create_secret(deployment_origin, 'coverage_origin',
      'AFF4-L Coverage Lab: origin called by pg_cron');
  else
    perform vault.update_secret(existing, deployment_origin);
  end if;

  if not exists (select 1 from vault.secrets where name = 'coverage_internal_secret') then
    -- Two random UUIDs (gen_random_uuid uses a cryptographic random source):
    -- 64 hex characters, 244 random bits.
    perform vault.create_secret(
      replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''),
      'coverage_internal_secret',
      'AFF4-L Coverage Lab: X-Coverage-Internal-Secret for /api/internal/*');
  end if;
end
$$;

-- The request stays open while the function works through its batch (its time
-- budget is below the function's 300 s maximum), so the timeout is generous.
select cron.schedule(
  'coverage-process',
  '* * * * *',
  $job$
  select net.http_post(
    url := (select decrypted_secret from vault.decrypted_secrets where name = 'coverage_origin')
           || '/api/internal/process',
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'X-Coverage-Internal-Secret',
      (select decrypted_secret from vault.decrypted_secrets where name = 'coverage_internal_secret')
    ),
    body := '{}'::jsonb,
    timeout_milliseconds := 290000
  );
  $job$
);

select cron.schedule(
  'coverage-maintenance',
  '17 * * * *',
  $job$
  select net.http_post(
    url := (select decrypted_secret from vault.decrypted_secrets where name = 'coverage_origin')
           || '/api/internal/maintenance',
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'X-Coverage-Internal-Secret',
      (select decrypted_secret from vault.decrypted_secrets where name = 'coverage_internal_secret')
    ),
    body := '{}'::jsonb,
    timeout_milliseconds := 290000
  );
  $job$
);
