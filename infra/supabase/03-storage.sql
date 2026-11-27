-- AFF4-L Coverage Lab: Supabase setup, step 3 of 5 (docs/operations/deployment.md).
--
-- The private Storage bucket for container files and manual-run evidence.
-- Run once as `postgres` in the SQL editor. Safe to run again.
--
-- The bucket is private and has no row level security policies on
-- storage.objects, so the `anon` and `authenticated` roles (and with them the
-- public anon key) can neither list, read nor write it. Only the api reaches
-- it, with the service key in COVERAGE_SUPABASE_SERVICE_KEY; the browser gets
-- short-lived signed URLs for one upload or one download (ADR 0005).
--
-- file_size_limit is in bytes: 25 MiB = 26214400 (PRD section 8). The api
-- validates every upload again in memory before it records it.

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('containers', 'containers', false, 26214400, null)
on conflict (id) do update
  set public = false,
      file_size_limit = excluded.file_size_limit,
      allowed_mime_types = excluded.allowed_mime_types;
