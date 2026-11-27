# ADR 0005: Hosting on Vercel and Supabase, presentation on Windows

Status: accepted by the project owner, 2026-11-27 (replaces the same-day
version that put the api on a Linux server)

## Context

The owner wants no server to run: the public deployment on Vercel and
Supabase only, and the course presentation on the Windows 11 development
machine. Two facts shape the design:

- Vercel Functions accept request bodies of at most 4.5 MB
  (vercel.com/docs/functions/limitations), while PRD section 8 allows 25 MB
  uploads.
- Vercel runs request-scoped functions, so there is no long-lived worker and
  no persistent disk.

## Decision

| Part | Where |
| --- | --- |
| Web (`apps/web`, static build) | Vercel, same project and origin as the api |
| Api (`apps/api`, FastAPI ASGI app) | Vercel Python 3.13 function serving `/api/*` |
| Database | Supabase PostgreSQL 17, schema `coverage` |
| Container files and manual-run evidence | Supabase Storage, private bucket `containers` |
| Schedules | Supabase `pg_cron` with `pg_net` calling the api's internal endpoints |
| Nightly backup | GitHub Actions: `pg_dump` through the session pooler, encrypted, kept 7 days as a workflow artifact |
| aff4-forensic runs | CLI on Linux (CI), manifests imported into the run set (ADR 0006) |
| Course presentation | Windows 11, local (`docs/operations/windows-demo.md`) |

Rules that follow:

1. **One origin.** The browser loads the web and calls `/api/*` on the same
   Vercel origin, so the session cookie is first-party (`HttpOnly`, `Secure`,
   `SameSite=Lax`), CSRF uses the `coverage_csrf` cookie and the
   `X-CSRF-Token` header as before, and no CORS is needed. A custom domain is
   optional.
2. **Uploads bypass the function.** The api issues a signed upload URL for
   one object path in the private bucket; the browser uploads the file there;
   the api then downloads the object into memory, validates it with
   `read_container` and records it, or deletes it when it is rejected. Built
   and mutated containers are written to the bucket by the api. Downloads use
   short-lived signed URLs. Storage is reached with httpx through the Storage
   REST API; no Supabase SDK is added.
3. **Database connections.** The function connects through Supabase's
   transaction pooler (port 6543) with psycopg prepared statements disabled,
   because every invocation opens short connections. Migrations, backups and
   the restore drill use the session pooler (port 5432). The lab's tables and
   the Procrastinate queue live in the `coverage` schema, which is not in the
   Data API's exposed schemas, and the lab connects with its own role.
4. **Secrets.** The database URL, the Storage service key, the OAuth client
   secrets and the internal-endpoint secret are Vercel environment variables
   of the api function only. They are never sent to the browser and never
   passed to verifier subprocesses.
5. **Local storage backend.** Development, tests and the Windows
   presentation use a local directory instead of Supabase Storage, behind the
   same storage interface, so they work offline.
6. **Windows presentation.** The api runs with Uvicorn, the web with
   `vite preview`, the database on the local PostgreSQL 17 service, and a
   local loop calls the queue processing that `pg_cron` calls in production.

## Consequences

- No server to provision, patch or monitor; Linux server infrastructure
  (systemd units, Caddy, deploy scripts) is removed from `infra/`.
- The free plans suffice for the presentation and small use. The PRD's full
  sizing needs paid plans; Supabase free projects also pause after a period
  of inactivity.
- Vercel Hobby is for non-commercial use, which fits a course project.
- Verifier isolation is weaker than the PRD first asked for; ADR 0006 records
  the accepted risk.
