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
   | `COVERAGE_GITHUB_CLIENT_ID`, `COVERAGE_GITHUB_CLIENT_SECRET` | the local OAuth app (step 3) |
   | `COVERAGE_ADMIN_SUBJECTS` | `github:<your numeric GitHub id>` (from `https://api.github.com/users/<login>`) |
   | `COVERAGE_INTERNAL_SECRET` | any long random value (the loop calls the batch function directly) |
   | `COVERAGE_OPENSSL` | only if `openssl` is not on PATH |
   | `VITE_COVERAGE_STORAGE_ORIGIN` | empty |

3. Register a GitHub OAuth app for local use only (GitHub > Settings >
   Developer settings > OAuth Apps > New OAuth App):

   | Field | Value |
   | --- | --- |
   | Homepage URL | `http://localhost:4173` |
   | Authorization callback URL | `http://localhost:4173/api/auth/github/callback` |

   Never reuse the production OAuth app. Google sign-in works the same way with
   an OAuth client whose redirect URI is
   `http://localhost:4173/api/auth/google/callback`; it is optional for the
   presentation.

## 3. Start and stop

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

### Starting from an empty state (cleaning the database)

To demonstrate the application when the database is empty (no demonstration run
set, no containers, no runs), start with `-Clean` (which clears the database
and stored files and skips `seed-demo`):

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Clean -OpenBrowser
```

Combine `-Clean -SkipSetup` for a fast restart into an empty state without
re-syncing packages or rebuilding the web bundle, or pass `-NoSeed` to skip
seeding without clearing existing rows. Add `-KeepUsers` with `-Clean` to keep
registered accounts and active sessions while clearing all lab data.

To clear the database and stored files on demand (for example between rehearsal
runs or in `Supabase` mode):

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\reset-database.ps1
```

Options on `reset-database.ps1`:

- `-Force`: skip the `RESET` confirmation prompt.
- `-KeepUsers`: keep accounts, active sessions, sign-in states and the erasure ledger.
- `-SeedDemo`: immediately rebuild the public demonstration run set after clearing.
- `-Mode Supabase`: target the test project configured in `.env.supabase`.

The underlying management command can also be invoked directly when environment
variables are already loaded:
`uv run --package coverage-api python -m coverage_api.manage reset-db --yes`
(supports `--keep-users` and `--seed-demo`).

The script never prints a setting's value, only the names of missing or
invalid ones. It sets the variables for the started processes and removes
them from the calling console again. The process list is kept in
`%LOCALAPPDATA%\coverage-lab-demo\processes.json`.

Retention (uploads after 14 days) and account deletion (within 24 hours) run
hourly on Vercel through `pg_cron`. Locally, run them by hand when needed:
`uv run --package coverage-api python -m coverage_api.manage maintenance`.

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
   | `COVERAGE_PUBLIC_URL`, OAuth, admin subjects, internal secret, OpenSSL | as in `.env` |

3. Start:

   ```powershell
   powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Mode Supabase -OpenBrowser
   ```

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
| Every page, sign-in with GitHub, sessions, CSRF, the Origin check | yes | yes | |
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
   set without signing in; sign in; build a reference container (SHA-256 and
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
| "port 8000/4173 is already in use" | an earlier demo still runs: `start-demo.ps1 -Stop` |
| "the service postgresql-x64-17 is Stopped" | start the service (administrator PowerShell) |
| GitHub says "redirect_uri is not associated" | the OAuth app's callback must be exactly `http://localhost:4173/api/auth/github/callback` |
| Signed in, but every request is anonymous | the browser dropped the Secure cookie on http; use Chrome or Edge and open `http://localhost:4173`, not `127.0.0.1` |
| Runs stay queued | the process-loop window shows the error; it needs the same settings as the api |
| The process loop does not stop cleanly | Procrastinate cannot shut down gracefully on Windows; `-Stop` ends the process tree |
