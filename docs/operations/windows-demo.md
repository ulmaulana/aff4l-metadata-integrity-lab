# Windows: presentation and local feature tests

AFF4-L Coverage Lab runs on the Windows 11 development machine for the course
presentation and for testing every feature before (and besides) a Vercel
deployment. `infra\dev\start-demo.ps1` (Windows PowerShell 5.1) starts it in
one of two modes:

| Mode | Database | Container files | Queue processing | Settings |
| --- | --- | --- | --- | --- |
| `Offline` (default, the presentation) | local service `postgresql-x64-17` | local directory (`COVERAGE_STORAGE_BACKEND=local`) | `manage process-loop` | `.env` |
| `Supabase` | the Supabase project: transaction pooler (port 6543) for the api, as on Vercel; session pooler (port 5432) for migrations | Supabase Storage bucket `containers`, uploads through signed URLs | `manage process-loop` | `.env.supabase` |

Both modes run three processes, each in its own window:

| Window | Command |
| --- | --- |
| api | `uv run --package coverage-api uvicorn coverage_api.main:app --host 127.0.0.1 --port 8000` |
| process loop | `uv run --package coverage-api python -m coverage_api.manage process-loop`, the same batch function `pg_cron` triggers on Vercel (ADR 0006) |
| web | `pnpm --filter web preview --host 127.0.0.1 --port 4173`, which proxies `/api` to the api, so the browser sees one origin: `http://localhost:4173` |

**Runs are not sandboxed.** Verifiers run inside the api process, without
network isolation, as on Vercel; every manifest records `sandboxed: false`
(ADR 0006). Only the reference verifier and the OpenSSL command line run;
factum-rs and Gemino are manual verifiers, and aff4-forensic results are
imported from Linux CLI runs.

## 1. Prerequisites

- uv 0.11.21, Node.js 24.21, pnpm 10.19 (`uv --version`, `node --version`,
  `pnpm --version`).
- OpenSSL 3.0 command line: `openssl version` (on this machine Anaconda's
  OpenSSL 3.0.18); otherwise set `COVERAGE_OPENSSL` to its full path.
- Offline mode: the Windows service `postgresql-x64-17` running. The script
  only reads its status; start it yourself if needed (Services, or
  `Start-Service postgresql-x64-17` in an administrator PowerShell).
- Chrome or Edge. The session cookie is `Secure`; Chromium browsers accept
  Secure cookies on `http://localhost`.
- Ports 8000 and 4173 free.

The script checks all of these and lists what is missing.

## 2. First-time setup (Offline mode)

1. Create the role and the databases (prompts for the PostgreSQL superuser
   password; never changes existing databases):

   ```powershell
   powershell -ExecutionPolicy Bypass -File infra\dev\setup-database.ps1
   ```

   It prints `COVERAGE_DATABASE_URL`, `COVERAGE_ADMIN_DATABASE_URL` and
   `COVERAGE_TEST_DATABASE_URL` lines.

2. Create `.env` from the template and fill it in:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

   | Setting | Offline value |
   | --- | --- |
   | `COVERAGE_DATABASE_URL`, `COVERAGE_ADMIN_DATABASE_URL`, `COVERAGE_TEST_DATABASE_URL` | the lines printed in step 1 |
   | `COVERAGE_STORAGE_BACKEND` | `local` |
   | `COVERAGE_STORAGE_DIR` | `.storage/containers` (git-ignored) |
   | `COVERAGE_PUBLIC_URL` | `http://localhost:4173` |
   | `COVERAGE_INTERNAL_SECRET` | any long random value (the loop calls the batch function directly) |
   | `COVERAGE_OPENSSL` | only if `openssl` is not on PATH |
   | `VITE_COVERAGE_STORAGE_ORIGIN` | empty |

3. Accounts are local (username and password, ADR 0007); sign-in needs no
   setting and works offline. Once the lab runs (section 3), open
   `http://localhost:4173`, register an account, then give it the admin role
   for the admin page:

   ```powershell
   uv run --package coverage-api python -m coverage_api.manage set-admin <username>
   ```

   The command reads `.env` like the api. A forgotten password is reset the
   same way: `manage reset-password <username>` asks for the new one twice
   (`--generate` prints a random one instead).

## 3. Start and stop

### Development: `pnpm dev`

For day-to-day work, one command in one terminal at the repository root:

```powershell
pnpm dev               # add --no-open to skip opening the browser
```

`infra/dev/dev.mjs` (plain Node, no dependencies) does the following:

1. Reads `.env`.
2. Checks `pnpm-lock.yaml` against the npm denylist.
3. Installs dependencies if `.venv` or `node_modules` is missing, the npm
   packages with `--ignore-scripts`.
4. Makes sure the database in `COVERAGE_DATABASE_URL` accepts connections. If
   it is local and down, it starts the lab cluster in
   `%LOCALAPPDATA%\coverage-lab-demo\pgdata` when that exists.
5. Applies the migrations.
6. Starts the api (Uvicorn with reload), the process loop and the Vite dev
   server on the port of `COVERAGE_PUBLIC_URL`.
7. Seeds the demonstration run set if there is none.
8. Opens `http://localhost:4173`.

Every line in the terminal is labelled `[db]`, `[api]`, `[queue]` or `[web]`.
Idle polls of the process loop are hidden. Ctrl+C stops the api, the loop and
the web; the database keeps running.

The Vite dev server reloads on every change but does not send the production
security headers. For the presentation, and to check those headers, use the
production build below.

### Presentation: `start-demo.ps1`

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -OpenBrowser
```

Unless `-SkipSetup` is given, the script first runs, in this order:
`uv sync --all-packages --locked`; `pnpm install --frozen-lockfile
--ignore-scripts`; `pnpm deps:check` (the npm denylist check, before any
package code runs); `uv run --package coverage-db alembic upgrade head`;
`uv run --package coverage-api python -m coverage_api.manage seed-demo` (the
public demonstration run set, labelled as demonstration data); `pnpm --filter
web build`. Then it starts the three windows, waits until
`http://127.0.0.1:8000/api/health` and the web answer, and prints the URL.

Stop everything (all three windows and their child processes) with:

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Stop
```

The script never prints a setting's value, only the names of missing or
invalid ones. It sets the variables for the started processes and removes
them from the calling console again. The process list is kept in
`%LOCALAPPDATA%\coverage-lab-demo\processes.json`.

Retention (uploads after 14 days) and account deletion (within 24 hours) run
hourly on Vercel through `pg_cron`. Locally, run them by hand when needed:
`uv run --package coverage-api python -m coverage_api.manage maintenance`.

### Starting from an empty state: `reset-db`

To empty the local database and the stored container files (a clean start for
development or before the presentation), stop the api and the process loop
(`start-demo.ps1 -Stop`, or Ctrl+C in the `pnpm dev` terminal) and run:

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\reset-database.ps1
```

The script reads `.env`, checks that the target is local, asks you to type
`RESET` and then runs `manage reset-db`. It empties every table of the
`coverage` schema and the job queue, restarts the identities and removes the
container files from `COVERAGE_STORAGE_DIR`, including the erasure ledger. The
schema and `alembic_version` stay, so the database is still at the migration
head and no migration is needed afterwards. Accounts are removed too, so
register a new account (and give it the admin role) after a full reset.

| Option | Effect |
| --- | --- |
| `-KeepUsers` | keeps the accounts (usernames, display names, password hashes, roles) and the erasure ledger; everything else is emptied and every session ends |
| `-SeedDemo` | builds the demonstration run set again right after the reset; the process loop then runs its queued runs |
| `-Force` | skips the `RESET` prompt |
| `-EnvFile <path>` | another settings file instead of `.env` |

The same command without the script (the prompt appears unless `--yes` is
given):

```powershell
uv run --package coverage-api python -m coverage_api.manage reset-db --keep-users --seed-demo
```

`start-demo.ps1` has matching switches for a clean start: `-Clean` empties
the database and the files after the migrations (or at once with
`-SkipSetup`) instead of seeding the demonstration run set, `-KeepUsers`
(only with `-Clean`) keeps the accounts, and `-NoSeed` skips the seeding
without clearing. `-Clean` asks no question and works in Offline mode only.
Without these switches the script behaves as before.

The reset is for the local setup only. `manage reset-db` refuses a database
whose host is not `localhost`, `127.0.0.1` or `::1` (or whose URL carries a
`host`, `hostaddr`, `service` or `servicefile` parameter), and any storage
backend other than the local directory. Before it changes anything it also
checks, on the open connection, that libpq reached a loopback address and
that the server is not a Supabase project, so it cannot empty Supabase even
through a tunnel. It empties only the lab's schema, in one transaction, so a
refused check or a lock timeout removes no row. It prints its counts (tables, files) and
never the connection string, usernames or file contents.

## 4. Supabase mode

Use it to test, from Windows, what the Offline mode cannot: the pooler
settings, Storage and signed-URL uploads. It talks to a real Supabase project,
so use a separate test project, not the production one: the setup steps run
the migrations and seed the demo run set there.

1. Prepare the Supabase project with `infra/supabase/01-role.sql` to
   `03-storage.sql` (`deployment.md`, section 3). `04-schedules.sql` is not
   needed: the local process loop replaces `pg_cron`.
2. Create `.env.supabase` (git-ignored, like every `.env.*` except the
   template) with the same keys as `.env`, and these values:

   | Setting | Supabase-mode value |
   | --- | --- |
   | `COVERAGE_DATABASE_URL` | transaction pooler, port 6543, user `coverage_app.<project-ref>`, `sslmode=require` |
   | `COVERAGE_ADMIN_DATABASE_URL` | session pooler, port 5432 (migrations) |
   | `COVERAGE_STORAGE_BACKEND` | `supabase` |
   | `COVERAGE_SUPABASE_URL` | `https://<project-ref>.supabase.co` |
   | `COVERAGE_STORAGE_BUCKET` | `containers` |
   | `COVERAGE_SUPABASE_SERVICE_KEY` | the test project's service key |
   | `VITE_COVERAGE_STORAGE_ORIGIN` | the same origin as `COVERAGE_SUPABASE_URL` |
   | `COVERAGE_PUBLIC_URL`, internal secret, OpenSSL | as in `.env` |

3. Start:

   ```powershell
   powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Mode Supabase -OpenBrowser
   ```

   Accounts live in the test project's database: register there as well, and
   grant the admin role with the commands of `deployment.md`, section 5, using
   the test project's session pooler URL.

   The script refuses to start when the api URL is not on port 6543, the
   migration URL not on port 5432, the storage backend not `supabase`, or the
   web's storage origin differs from the project URL. The web build gets
   `VITE_COVERAGE_STORAGE_ORIGIN`, so its Content-Security-Policy lists the
   project origin in `connect-src` exactly as the deployed headers do.

Verify on the first Supabase-mode run: the browser's upload to the signed URL
succeeds from `http://localhost:4173` (Storage must accept the cross-origin
request); the browser console shows no CSP violation.

## 5. What each mode tests

| Area | Offline | Supabase | Only a Vercel deployment |
| --- | --- | --- | --- |
| Every page, registration and sign-in, sessions, CSRF, the Origin check | yes | yes | |
| Builder, upload validation, mutations M1 to M12, reference verifier, OpenSSL CMS verification (with Windows OpenSSL 3.0.18) | yes | yes | |
| Queue processing in batches, at most 5 runs at once, the page's own process call | yes (local loop) | yes (local loop, through the transaction pooler) | |
| Coverage matrix, metadata diff, export, share links, admin page, account deletion | yes | yes | |
| Local storage backend | yes | | |
| Supabase transaction pooler with prepared statements disabled, Procrastinate without LISTEN/NOTIFY (PRD section 12) | | yes | |
| Session pooler for migrations | | yes | |
| Supabase Storage: signed upload and download URLs, the private bucket, the 25 MiB limit | | yes | |
| The Python runtime on Vercel, including whether `openssl` exists there (PRD section 12) | | | yes |
| The 4.5 MB function request body limit (uploads must bypass it) | | | yes |
| `maxDuration` (300 s on Hobby) against the batch time budget | | | yes |
| Cold starts and bundle size | | | yes |
| `pg_cron` and `pg_net` calling the deployed `/api/internal/process` and `/api/internal/maintenance` with the Vault secret | | | yes |
| The security headers as Vercel sends them (`vercel.json`) | | | yes (locally `vite preview` sends the same set from `apps/web/security-headers.mjs`) |

## 6. Feature test before a deployment

Run in this order, in either mode:

1. `uv run --locked pytest` and the rest of `infra\ci\ci.ps1` (needs
   `COVERAGE_TEST_DATABASE_URL`).
2. `pnpm --filter web e2e`: the Playwright suite. It builds the web and starts
   its own `vite preview` on port 4317 with the production headers
   (`apps/web/playwright.config.ts`), next to the demo's port 4173.
3. With the demo running, by hand in the browser: open the public demo run
   set without signing in; register; build a reference container (SHA-256 and
   SHA-512, detached CMS signature); upload a container; mutate it (for
   example M1 and M8) and watch the runs finish; open the coverage matrix and
   switch hash algorithm and signature form; open a metadata diff with the
   hash dot grids; export CSV and JSON; create a share link and open it in a
   private window; record a manual result; check the admin page (queue,
   verifier adapter health with the OpenSSL version, users); delete a test
   account.

## 7. What the audience sees

1. **The public demo run set**, before anyone signs in: the coverage matrix of
   the bundled sample containers, clearly labelled as demonstration data, and
   the method page.
2. **A live mutation run.** Sign in, build a reference container from the
   bundled samples, apply one mutation (for example M1, an edited value in
   `information.turtle`, or M8, a signature from another key) and start the
   runs. The run strip fills as the process loop finishes each run; open a
   run to show its manifest: specification revision, digests, the recipe,
   the OpenSSL version, the captured output and `sandboxed: false`.
3. **The coverage matrix**: mutations by verifiers, one status mark per cell
   (never color alone), detected / supported per verifier, switchable between
   SHA-256 and SHA-512 and between signature forms. The aff4-forensic column
   comes from imported CLI runs (marked as imported); factum-rs and Gemino
   cells are manually recorded results (marked as manual).
4. **A metadata diff**: the line diff of the changed member between source and
   mutated container, and the recorded and recomputed digests as dot grids
   with the differing bits highlighted.

## 8. Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| "port 8000/4173 is already in use" | an earlier demo still runs: `start-demo.ps1 -Stop`; or another `pnpm dev` terminal is open: Ctrl+C there |
| "the service postgresql-x64-17 is Stopped" | start the service (administrator PowerShell) |
| Registration or sign-in answers "Request check failed" | the page was opened on another origin than `COVERAGE_PUBLIC_URL`, or its CSRF cookie is gone: open `http://localhost:4173` and reload |
| "Sign-in paused: too many attempts" | ten wrong passwords for one username (or thirty from one address) within 15 minutes; it ends with the 15-minute window, so wait for the time shown |
| An account migrated from GitHub or Google sign-in (`github-<id>`, `google-<id>`) cannot sign in | it has no password yet: `manage reset-password <username>` |
| The admin page says it is for the project admin only | grant the role: `manage set-admin <username>` |
| Signed in, but every request is anonymous | the browser dropped the Secure cookie on http; use Chrome or Edge and open `http://localhost:4173`, not `127.0.0.1` |
| Runs stay queued | the process-loop window shows the error; it needs the same settings as the api |
| The migrations or the api fail on a database that was migrated by the earlier teammate branch (its revision `0003_local_accounts` has the same id `0003` as our `0003`, so Alembic believes the schema is current) | `reset-db` keeps the schema, so it cannot fix this. Stop the lab, delete the old lab schema and migrate again (this removes all lab data): `& "C:\Program Files\PostgreSQL\17\bin\psql.exe" -h 127.0.0.1 -U coverage -d coverage -c "DROP SCHEMA IF EXISTS coverage CASCADE"` (it asks for the role password), then `uv run --package coverage-db alembic upgrade head`, then `reset-database.ps1 -Force` to clear the local container files |
| `reset-db` says the database is not on this machine, or the storage is not the local directory | by design: `COVERAGE_DATABASE_URL` must point at `localhost` or `127.0.0.1` and `COVERAGE_STORAGE_BACKEND` must be `local`; a remote or Supabase target is never reset |
| `reset-db` says the lab schema does not exist yet | the database was never migrated: run `uv run --package coverage-db alembic upgrade head` first |
| `reset-db` fails with a lock timeout | the api or the process loop still holds the tables: stop them first (`start-demo.ps1 -Stop`) and run it again |
| The process loop does not stop cleanly | Procrastinate cannot shut down gracefully on Windows; `-Stop` ends the process tree |
