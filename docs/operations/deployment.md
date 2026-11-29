# Deployment: Vercel and Supabase

How AFF4-L Coverage Lab is deployed. There is no server to run
(`docs/adr/0005-hosting.md`, `docs/adr/0006-run-execution.md`):

| Part | Where |
| --- | --- |
| Web (`apps/web`, static Vite build) | Vercel, service `web`, path `/` |
| Api (`apps/api`, FastAPI `coverage_api.main:app`) | Vercel Python 3.13 function, service `api`, path `/api/*` |
| Database (rows, sessions, Procrastinate queue) | Supabase PostgreSQL 17, schema `coverage` |
| Container files, manual-run evidence | Supabase Storage, private bucket `containers` |
| Queue processing, retention, account deletion | Supabase `pg_cron` + `pg_net` calling `/api/internal/*` |
| Nightly backup | GitHub Actions, `.github/workflows/backup.yml` (`backup-and-restore.md`) |
| aff4-forensic runs | `coverage-lab` on Linux (CI), manifests imported (section 10) |

The browser talks to one origin (`https://<project>.vercel.app` or a custom
domain): the session cookie is first-party and no CORS is involved.

Status: written on 2026-11-27 against the Vercel and Supabase documentation
cited below. **No deployment has been made yet**, so every step here is
unexercised against the real platforms; items that the documentation leaves
open are marked "Verify on the first deployment".

## 1. What Vercel documents (sources)

| Fact | Source |
| --- | --- |
| One project can hold several services (a frontend and a Python backend) on one domain; `services` in `vercel.json`, public routing by top-level `rewrites` with `{"service": ...}` destinations; Services are in Beta on all plans | https://vercel.com/docs/services |
| A service receives the original request path: `/api/users` reaches the backend as `/api/users`, so the api keeps its `/api` prefix | https://vercel.com/docs/services/routing |
| Service fields: `root`, `framework`, `entrypoint` (`module:app` for Python ASGI), `installCommand`, `buildCommand`, `outputDirectory`, `functions`, `headers`, `rewrites`; `functions`, `buildCommand` and the like are not valid at the top level in services mode | https://vercel.com/docs/services/config-reference |
| Python 3.12 (default), 3.13 and 3.14; the version comes from `pyproject.toml` (`requires-python`), `.python-version` or `Pipfile.lock` | https://vercel.com/docs/functions/runtimes/python |
| Dependencies from `pyproject.toml` (with or without `uv.lock`), `requirements.txt` or `Pipfile`; uv is the installer for all Python builds | https://vercel.com/docs/functions/runtimes/python, https://vercel.com/changelog/python-package-manager-uv-is-now-available-for-builds-with-zero |
| Entrypoints: `app.py`, `index.py`, `main.py`, ... at the root or in `src/`/`app/`, or a configured `module:variable` | https://vercel.com/docs/frameworks/backend/fastapi |
| Python bundle limit 500 MB uncompressed; `excludeFiles` in `functions` | https://vercel.com/docs/functions/limitations |
| Maximum duration: Hobby 300 s (default and maximum); Pro 300 s default, 800 s maximum | https://vercel.com/docs/functions/limitations |
| Request bodies up to 4.5 MB; responses up to 4.5 MB unless streamed | https://vercel.com/docs/functions/limitations |
| Memory: Hobby 2 GB / 1 vCPU | https://vercel.com/docs/functions/limitations |
| pnpm version: from `pnpm-lock.yaml` (`lockfileVersion: 9.0` means pnpm 9 or 10) unless Corepack is enabled, which uses the `packageManager` field | https://vercel.com/docs/package-managers |

### Python dependencies from the uv workspace

The api is a uv workspace member: `apps/api/pyproject.toml` depends on
`coverage-core` and `coverage-db` with `{ workspace = true }` sources, and the
only `uv.lock` is at the repository root. Vercel documents `pyproject.toml`
and `uv.lock` support but **does not document workspace members or path
dependencies** for a service whose root is a subdirectory. The configuration
therefore relies on uv's own behaviour: run inside `apps/api`, uv finds the
workspace root (the repository root `pyproject.toml` with
`[tool.uv.workspace]`) and installs from the root `uv.lock`, including the two
local packages.

Vercel's build settings say that a build can read files outside a root
directory by default ("Include files outside the root directory in the Build
Step"; https://vercel.com/docs/builds/configure-a-build#root-directory), so
`../../packages` and the root `uv.lock` are present during the build; keep
that setting on.

Verify on the first deployment: the build log of the `api` service lists
`coverage-core` and `coverage-db` as installed and the function imports
`vercel_app`. If Vercel does not resolve the workspace members, the build
fails (it cannot succeed silently without the two packages). A fallback is
not configured, and the obvious one may not be available: the same page says
the install command can be replaced for Node.js functions only ("You cannot
customize the Install Command for other runtimes"), and it does not say
whether a Python service's `installCommand` is honoured. If it is, the
service would install from a file generated by `uv export --package
coverage-api --no-dev --frozen --no-editable --no-hashes`, never committed and
never written by hand; the export lists the workspace members as paths
relative to the repository root (`./packages/core`, `./packages/db`,
`./apps/api`). If it is not, the decision goes back to the owner (for example
publishing the two packages as wheels inside the repository).

### The entry shim

`apps/api/vercel_app.py` is the function entry (`"entrypoint":
"vercel_app:app"` in the `api` service). It only imports the existing app:
`from coverage_api.main import app`. No new top-level folder is needed; the
classic `/api` directory convention is not used.

## 2. `vercel.json`

The root `vercel.json` is generated by `infra/vercel/vercel-config.mjs` and
committed. It defines:

- service `web`: root `apps/web/`, framework `vite`, output `dist`, SPA
  fallback to `index.html` for every path outside `/assets/`, long-lived cache
  headers for hashed assets, and the security headers;
- service `api`: root `apps/api/`, framework `fastapi`, entrypoint
  `vercel_app:app`, `maxDuration: 300` (the Hobby maximum; the queue batch has
  its own, shorter time budget, ADR 0006), tests excluded from the bundle;
- top-level rewrites: `/api/(.*)` to `api`, everything else to `web`.

Install command of the web service, in this order:

1. `test "$(pnpm --version)" = "10.19.0"`: fails when Vercel picked another
   pnpm;
2. `node ../../infra/vercel/vercel-config.mjs --check`: fails when the
   committed headers do not match `VITE_COVERAGE_STORAGE_ORIGIN`;
3. `pnpm install --frozen-lockfile --ignore-scripts`;
4. `pnpm --workspace-root run deps:check`: the npm denylist check, before any
   package code runs.

Build command: `pnpm --filter web build`.

Security headers of the web: the single source is
`apps/web/security-headers.mjs` (the web's own module, which `vite preview`
also sends and an e2e test compares): `Content-Security-Policy` (`default-src
'self'; script-src 'self'; style-src 'self'; connect-src 'self'
<storage origin>; object-src 'none'; base-uri 'self'; form-action 'self';
frame-ancestors 'none'`), `Strict-Transport-Security`,
`X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` and
`Permissions-Policy`. `connect-src` adds the Supabase project origin because
the browser uploads straight to Storage with a signed URL. Vercel cannot
evaluate JavaScript or environment variables inside `vercel.json`, so the
generator writes the headers for one project origin:

```powershell
$env:VITE_COVERAGE_STORAGE_ORIGIN = 'https://<project-ref>.supabase.co'
node infra/vercel/vercel-config.mjs
Remove-Item Env:VITE_COVERAGE_STORAGE_ORIGIN
```

Commit the result. CI runs `--check-committed`, which regenerates the file
from the origin it already contains and fails if the header module changed
without a regenerated `vercel.json`. The repository currently holds the
placeholder origin `https://your-project-ref.supabase.co`, so a deployment
fails at the check until the owner regenerates the file for the real project.

Verify on the first deployment: the `functions` key `vercel_app.py` matches
the api function (Vercel fails the build when a `functions` pattern matches
nothing), and the install command runs from the service root (`apps/web`), as
the relative path `../../infra/...` assumes.

## 3. Supabase setup

Create a project in a region close to the Vercel function region (Vercel's
default is `iad1`, US East). Free projects are paused after a period of
inactivity; a deployment that must stay reachable needs a plan that does not
pause (https://supabase.com/pricing).

Run the scripts in `infra/supabase/` in order, as the `postgres` role, in the
SQL editor (Database > SQL Editor) or with `psql` through the session pooler:

| Step | Script | What it does |
| --- | --- | --- |
| 1 | `01-role.sql` | Role `coverage_app`: LOGIN, not superuser, no CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS, NOINHERIT, connection limit 40. No password in the script |
| 1b | psql: `\password coverage_app` | Sets the password, prompted and sent hashed, never in a file or the SQL history |
| 2 | `02-schema.sql` | Schema `coverage` owned by `coverage_app`; no access for `PUBLIC`, `anon`, `authenticated`, `service_role`; default privileges closed |
| 3 | `03-storage.sql` | Private bucket `containers`, 25 MiB file size limit, no storage policies (only the service key reaches it) |
| 4 | `04-schedules.sql` | After the first deployment: `pg_cron` + `pg_net`, Vault secrets `coverage_origin` and `coverage_internal_secret`, jobs `coverage-process` (every minute) and `coverage-maintenance` (hourly) |
| 5 | `05-verify.sql` | Read-only checks with the expected result next to each query |

Steps 1 and 2 were run on 2026-11-27 against a throwaway PostgreSQL 17.5
cluster that imitates Supabase (a non-superuser `postgres` with CREATEROLE,
plus `anon`, `authenticated` and `service_role`); the checks of step 5 for the
role and the schema returned the expected values. That run found and fixed one
problem: PostgreSQL lets only superusers name `NOSUPERUSER`, `NOREPLICATION`
or `NOBYPASSRLS` in `ALTER ROLE`, so the attributes are set on `CREATE ROLE`
only. Steps 3 and 4 use Supabase-only schemas (`storage`, `vault`, `cron`,
`net`) and have not been run yet.

To set the password from Windows (PowerShell; the connection string comes from
the dashboard's Connect dialog, "Session pooler"):

```powershell
& 'C:\Program Files\PostgreSQL\17\bin\psql.exe' "postgresql://postgres.<project-ref>@<pooler-host>:5432/postgres?sslmode=require"
# then, inside psql:
#   \password coverage_app
```

**Data API.** In the dashboard's API settings (Data API), the "Exposed
schemas" list must not contain `coverage` (the default list is `public` and
`graphql_public`). Even if it were added by mistake, step 2 leaves the Data
API roles without USAGE on the schema; `05-verify.sql` check 3 proves it.
Supabase Auth is not used.

**Connection strings** (dashboard > Connect). The user name for a custom role
on the shared pooler is `coverage_app.<project-ref>`; the shared pooler is
IPv4 only (https://supabase.com/docs/guides/database/connecting-to-postgres).

| Purpose | Variable | Pooler | Port |
| --- | --- | --- | --- |
| Api function | `COVERAGE_DATABASE_URL` | transaction | 6543 |
| Migrations, the restore drill, imports from a developer machine | `COVERAGE_ADMIN_DATABASE_URL` | session | 5432 |
| Nightly backup (GitHub Actions secret) | `COVERAGE_BACKUP_DATABASE_URL` | session | 5432 |

Example (placeholders): `postgresql+psycopg://coverage_app.<project-ref>:<password>@aws-<n>-<region>.pooler.supabase.com:6543/postgres?sslmode=require`.
Encode special characters in the password (`%40` for `@` and so on). The api
disables psycopg prepared statements on the transaction pooler (PRD
section 7); Procrastinate runs without LISTEN/NOTIFY there (ADR 0006). Whether
Procrastinate's batch processing works through the transaction pooler is an
open item of PRD section 12; the Windows "Supabase" mode
(`windows-demo.md`) tests it before Vercel does.

`sslmode=require` encrypts but does not authenticate the server. For
`verify-full`, download the CA certificate from Database settings > SSL
Configuration (`prod-ca-2021.crt`) and add
`&sslmode=verify-full&sslrootcert=<path>` for migrations and backups run from
your machine (https://supabase.com/docs/guides/platform/ssl-enforcement).
For the function it would mean shipping the certificate in the bundle; that is
not configured.

## 4. Vercel project

1. Import the Git repository as one project. Root Directory: the repository
   root (the services in `vercel.json` set their own roots). Framework preset:
   left to `vercel.json`.
2. Settings > Build and Deployment > Node.js Version: 24.x.
3. Environment variable `ENABLE_EXPERIMENTAL_COREPACK=1` so Vercel uses the
   `packageManager` field (`pnpm@10.19.0`) instead of choosing pnpm 9 or 10
   from the lockfile (https://vercel.com/docs/builds/configure-a-build#corepack).
   The install command fails if any other pnpm runs.
4. Environment variables (Production, and Preview if previews should work):

| Variable | Secret | Value |
| --- | --- | --- |
| `COVERAGE_DATABASE_URL` | yes | transaction pooler URL, section 3 |
| `COVERAGE_ADMIN_DATABASE_URL` | yes | session pooler URL (only needed if the deployment itself runs maintenance that uses it; migrations run from a developer machine) |
| `COVERAGE_STORAGE_BACKEND` | no | `supabase` |
| `COVERAGE_SUPABASE_URL` | no | `https://<project-ref>.supabase.co` |
| `COVERAGE_STORAGE_BUCKET` | no | `containers` |
| `COVERAGE_SUPABASE_SERVICE_KEY` | yes | the project's service key (dashboard > API keys) |
| `COVERAGE_INTERNAL_SECRET` | yes | the value of Vault secret `coverage_internal_secret` (step 4). It also keys the erasure ledger: rotate it only when no account deletion was requested in the last 8 days (`backup-and-restore.md`, section 1) |
| `COVERAGE_PUBLIC_URL` | no | the deployment origin, e.g. `https://<project>.vercel.app` |
| `COVERAGE_LOG_LEVEL` | no | `INFO` |
| `COVERAGE_TRUSTED_IP_HEADER` | no | `x-real-ip` on Vercel, so the per-IP rate limit sees the client address (IPv6 clients are limited per /64); leave unset elsewhere |
| `COVERAGE_PROCESS_BUDGET_SECONDS` | no | time budget of one `pg_cron` batch, default `25` (allowed 1–200, well below the function's `maxDuration` of 300 s) |
| `COVERAGE_DATABASE_SCHEMA` | no | `coverage` (the default; must match `infra/supabase/02-schema.sql`) |
| `VITE_COVERAGE_STORAGE_ORIGIN` | no | the Supabase project origin; read by the web build and by the install-step check |
| `ENABLE_EXPERIMENTAL_COREPACK` | no | `1` |

Mark the secret ones as Sensitive. They are needed by the `api` service only.
Verify on the first deployment whether Vercel can restrict a variable to one
service; if it cannot, the web build also has them in its environment. Vite
puts only `VITE_`-prefixed values into the browser bundle, so nothing secret
reaches the browser either way, but npm packages that run during the web build
could read them. `--ignore-scripts` and the denylist check limit that risk;
they do not remove it.

## 5. Accounts and the first admin

Accounts are local: a username and a password, stored as an Argon2id hash
(`docs/adr/0007-local-accounts.md`). Sign-in needs no setting, provider
application or callback URL. Registration is open to every visitor, limited
per client address (PRD section 9).

The admin role is never given through the web or an environment variable.
Register the owner's account in the browser, then grant the role from a
developer machine through the session pooler (PowerShell). The commands below
use only the database; the storage directory is a placeholder the command
needs to start and never writes a file into:

```powershell
$env:COVERAGE_DATABASE_URL = '<session pooler URL, port 5432>'
$env:COVERAGE_PUBLIC_URL = 'https://<project>.vercel.app'
$env:COVERAGE_STORAGE_BACKEND = 'local'
$env:COVERAGE_STORAGE_DIR = Join-Path $env:TEMP 'coverage-manage'
uv run --locked --package coverage-api python -m coverage_api.manage set-admin <username>
Remove-Item Env:COVERAGE_DATABASE_URL, Env:COVERAGE_PUBLIC_URL, Env:COVERAGE_STORAGE_BACKEND, Env:COVERAGE_STORAGE_DIR
```

With the same variables, `manage set-admin <username> --revoke` takes the role
away, and `manage reset-password <username>` sets a new password for a user
who forgot theirs (it asks twice without echoing; `--generate` prints a random
one once). A reset ends every session of the account. There is no reset by
email: the lab collects no email addresses. Accounts that signed in through
GitHub or Google before migration 0004 are named `github-<id>` or
`google-<id>` and have no password until they are reset this way.

## 6. First deployment

1. Supabase steps 1, 1b, 2 and 3 (section 3).
2. Migrate from a developer machine through the session pooler (PowerShell):

   ```powershell
   $env:COVERAGE_DATABASE_URL = '<session pooler URL, port 5432>'
   uv run --locked --package coverage-db alembic upgrade head
   Remove-Item Env:COVERAGE_DATABASE_URL
   ```

   **Known blocker (2026-11-27):** `coverage_db/alembic/env.py` runs
   `CREATE SCHEMA IF NOT EXISTS "coverage"` unconditionally. PostgreSQL checks
   the CREATE privilege on the database before it checks whether the schema
   exists, so the lab role, which owns the schema but may not create schemas,
   gets `permission denied for database postgres` (reproduced on PostgreSQL
   17.5). The migration only runs once `env.py` checks `pg_namespace` first.
   CI reproduces this setup and fails at the Alembic step until then.
3. Seed the public demo run set the same way:
   `uv run --locked --package coverage-api python -m coverage_api.manage seed-demo`.
4. Generate `vercel.json` for the project's storage origin (section 2),
   commit and push. Create the Vercel project (section 4) and deploy.
5. Supabase step 4 with the deployment's origin, then copy the internal
   secret into Vercel and redeploy:

   ```sql
   select decrypted_secret from vault.decrypted_secrets where name = 'coverage_internal_secret';
   ```

6. Supabase step 5, then the checks: `GET /api/health` answers,
   `cron.job_run_details` shows succeeded runs and `net._http_response` shows
   status 200 after a few minutes, registration and sign-in work, an
   upload of a 25 MB container succeeds (it goes to Storage, not through the
   function), and a queued run finishes.
7. Register the owner's account in the browser and grant it the admin role
   (section 5).

## 7. Upgrades and rollback

Every push to the production branch deploys. Migrations run before the
deployment that needs them (section 6, step 2) and must stay backward
compatible for one release (add first, remove later), because Vercel's
Instant Rollback switches code only, never the schema. To undo a schema
change, restore the dump taken before it (`backup-and-restore.md`).

## 8. Health, logs and the admin page

- `GET /api/health`: the api is up and the database answers.
- Vercel dashboard > the deployment > Logs: the function's structured JSON
  logs (events only, never file contents, tokens, passwords or usernames).
- Supabase: `cron.job_run_details` (schedule runs) and `net._http_response`
  (HTTP status of each call), as in `05-verify.sql`.
- Admin page (accounts given the role with `manage set-admin`, section 5):
  queue depth and failures, users and quotas, the audit log and the verifier
  adapter health.

**Does the Vercel Python runtime have `openssl`?** (PRD section 12). The
reference verifier needs the OpenSSL command line for detached CMS. After the
first deployment, open the admin page's verifier adapter health: the reference
verifier reports the OpenSSL version it found, or that the command line is
missing. Record the answer in PRD section 12. If it is missing, the plan (not
implemented yet) is to bundle a Linux x86_64 OpenSSL 3.0 binary with the
function: build it from the official OpenSSL 3.0 source release, verified
against its published checksum and signature, in CI on a Linux image
compatible with Vercel's runtime; ship it inside `apps/api` within the 500 MB
bundle limit; point `COVERAGE_OPENSSL` at it; and keep recording the version
that runs in every manifest (Apache License 2.0). Until then, CMS runs on
Vercel end in Error with the reason, never in an inferred result.

## 9. Free-plan limits

- Vercel Hobby is for non-commercial use, which fits the course project; it
  has the 300 s maximum duration, 2 GB of memory and the 4.5 MB request body
  limit (https://vercel.com/docs/functions/limitations). Uploads bypass the
  function, so the body limit does not cap container size.
- Supabase free projects pause after a period of inactivity and have small
  database and storage quotas; PRD section 3's full sizing (500 accounts with
  up to 200 MB each) needs paid plans. Check the current quotas at
  https://supabase.com/pricing before opening the deployment to users.
- GitHub Actions artifacts count against the repository's storage quota; the
  backup keeps 7 days of small encrypted dumps.

## 10. aff4-forensic runs (CLI on Linux, imported)

The service never runs the aff4-forensic harness (ADR 0006). CI builds it
(`cargo build --locked --release` in `tools/aff4-forensic-harness`) and runs a
smoke test (`infra/ci/harness-smoke.sh`): a container built from the bundled
samples (fixture data), the baseline M12 and mutation M1 through
`coverage-lab run --verifier aff4-forensic`, with the recorded verdict,
result, exit code and output printed in the job log. The step fails when a
run ends in Error, so a broken harness never passes.

To fill a run set's aff4-forensic column:

1. Download the run set's source container from the app.
2. On Linux with the harness built (a CI runner or any Linux machine):

   ```bash
   COVERAGE_AFF4_FORENSIC_HARNESS=/path/to/aff4-forensic-harness \
     uv run --locked --package coverage-cli coverage-lab run source.aff4l \
     --verifier aff4-forensic --format json --output aff4-forensic-runs.json
   ```

3. Import `aff4-forensic-runs.json` into the run set in the app. The import
   accepts a manifest only when its recipe digest, source digest and mutated
   container digest match the run set's mutation and its verifier and version
   are a known adapter; imported runs are marked as imported everywhere.
