# CLAUDE.md

Guidance for Claude Code in this repository. This file stays at the repository
root. Read `docs/PRD.md` before any feature work and `docs/DESIGN.md` before
any change under `apps/web`.

## Project

AFF4-L Coverage Lab is a public, multi-user web application for a cryptography
course project titled "Evaluasi Cakupan Verifikasi Hash dan Tanda Tangan
Digital pada Metadata Kontainer Bukti AFF4-L v1.0 Alpha". It builds reference
AFF4-L evidence containers, changes one metadata element at a time, runs
several verifiers on each changed container and reports which changes each
verifier detects.

This is a complete product, not a prototype. Do not propose an MVP, a reduced
version or a "simple first pass". Every feature in `docs/PRD.md` ships to
production standard: tested, typed, secured and documented.

An "evidence container" here is an AFF4-L ZIP archive. Docker Compose is an
optional way to run the lab locally (`docker-compose.yml`, `infra/docker/`,
`docs/adr/0008-optional-docker-compose.md`). It is never required and is not
used in CI, in production or for the Windows presentation.

## Language

Everything in this repository is written in native English: code, identifiers,
comments, commit messages, UI copy, API messages, logs, tests and documents.
The only Indonesian text allowed is the official project title quoted above.

## Monorepo (mandatory)

This repository is a monorepo and must stay one. Never create a second
repository, a nested workspace or a top-level folder that is not listed here.

```
apps/
  web/        React single-page app (pnpm workspace member)
  api/        FastAPI HTTP service, including queue processing; deployed as a
              Vercel Python function (uv workspace member)
  cli/        Typer command-line tool (uv workspace member)
packages/
  core/       Python domain library: builder, reference verifier, mutator,
              verifier adapters, coverage (uv workspace member)
  db/         SQLModel models and Alembic migrations (uv workspace member)
  api-types/  TypeScript types generated from the OpenAPI schema (pnpm member)
tools/
  aff4-forensic-harness/   Small Rust binary wrapping the aff4-forensic crate
infra/        Vercel and Supabase configuration, backup and CI scripts,
              Windows presentation scripts, docker/ (optional local setup)
docker-compose.yml, .dockerignore   Optional local setup (ADR 0008)
docs/         PRD.md, DESIGN.md, research notes, test protocol, ADRs
.github/
  workflows/  ci.yml (calls infra/ci/ci.sh) and backup.yml (nightly dump)
```

There is no worker app: queued runs are processed by the api in short batches
(`docs/adr/0006-run-execution.md`).

Rules for new files:

- Before creating a file, decide which member owns it. If none fits, stop and
  ask instead of inventing a new top-level folder.
- Domain logic lives only in `packages/core`. `apps/api` and `apps/cli` are
  thin layers that call it. They never import each other.
- Database models and migrations live only in `packages/db`.
- `apps/web` talks to the API only through types from `packages/api-types`.
  Regenerate them when the OpenAPI schema changes; never edit them by hand.
- Python members use the `src/` layout with a `pyproject.toml` each. The root
  `pyproject.toml` holds `[tool.uv.workspace]` and shared tool settings. There
  is one `uv.lock` and one `pnpm-lock.yaml`, both at the root.
- Tests sit next to the member they test, in `tests/`.

## Stack (versions checked 2026-11-27)

- Python 3.13, uv 0.11.21, Ruff 0.17, mypy 2.4, pytest 9
- rdflib 7.6, cryptography 50, OpenSSL 3.0 command line for CMS verification
- FastAPI 0.165, Uvicorn 0.54, Pydantic 2.14, pydantic-settings 2.16,
  python-multipart, httpx
- PostgreSQL 17, psycopg 3.3, SQLModel 0.0.50, Alembic 1.20,
  Procrastinate 3.12 (PostgreSQL-backed job queue processed in batches, no
  Redis, no LISTEN/NOTIFY)
- Typer 0.29
- Node.js 24 LTS (24.21), pnpm 10.19, React 19, TypeScript 6.0, Vite 8,
  Tailwind CSS 4, shadcn/ui, TanStack Query 5, TanStack Table 9, ECharts 6,
  React Router 8
- Vitest 5, Playwright 1.65, ESLint 10 with typescript-eslint 8, Prettier 3
- Deployment: Vercel (web, and the api as a Python 3.13 function) and Supabase
  (PostgreSQL 17, Storage, `pg_cron`); GitHub Actions for CI and the nightly
  backup — `docs/adr/0005-hosting.md`. Supabase Storage is called with httpx
  through its REST API; do not add a Supabase SDK.

These versions match the development machine. Vercel builds with Node.js 24,
pnpm 10.19 and Python 3.13.

Approved additions (2026-11-27): httpx; openapi-typescript (generates
`packages/api-types`), @tailwindcss/vite, @vitejs/plugin-react, @types/react,
@types/react-dom, @types/node, @eslint/js, eslint-plugin-react-hooks, globals, the shadcn/ui
runtime (radix-ui, class-variance-authority, clsx, tailwind-merge),
@testing-library/react, jsdom, @google/design.md (the `designmd` command); the
Rust crate serde_json for the harness. The Anybody and Martian Mono fonts are
kept in the repository as OFL files, not installed as packages.

Do not upgrade TypeScript to 7: typescript-eslint 8 accepts TypeScript below
6.1 only. Do not add Redis, Celery, Kubernetes, an ORM other than SQLModel or
a second UI kit. Docker is allowed only as the optional local setup in
`docker-compose.yml` and `infra/docker/`: do not use it in CI, in production or
for the presentation, and do not add container images, registries or
orchestration beyond that setup. Ask before adding any dependency not listed
here.

npm packages are installed with `pnpm install --ignore-scripts` and the
lockfile is checked against the malicious package denylist before any package
code runs (`pnpm deps:check`). Pin exact versions.

## Development environment

Development happens on Windows 11 with PowerShell. The course presentation is
a local demonstration on the same Windows 11 machine
(`docs/operations/windows-demo.md`), with the database on the local
PostgreSQL 17 service and container files in a local directory. Production
runs on Vercel and Supabase only; there is no server to manage
(`docs/adr/0005-hosting.md`).

- Write commands and scripts that work in PowerShell. No bash-only syntax in
  documented commands. Use `pathlib` in Python and never hard-code path
  separators.
- OpenSSL is not part of Windows. On the development machine it comes from
  Anaconda (OpenSSL 3.0.18, `%USERPROFILE%\anaconda3\Library\bin`). Confirm
  with `openssl version`. Set `COVERAGE_OPENSSL` to a full path if a different
  binary is needed.
- PostgreSQL 17 runs natively as the Windows service `postgresql-x64-17`
  (binaries in `C:\Program Files\PostgreSQL\17\bin`). Point
  `COVERAGE_DATABASE_URL` at it; tests that need a database use
  `COVERAGE_TEST_DATABASE_URL`.
- Verifiers run inside the api process everywhere (development, the
  presentation and Vercel); runs are recorded as not sandboxed
  (`docs/adr/0006-run-execution.md`).
- There is no Rust toolchain on the development machine. The
  aff4-forensic harness is built with cargo in CI, where the CLI runs it and
  its manifests are exported for import.
- Locally, queued runs are processed by the same batch function that
  `pg_cron` calls in production, started by a loop command instead of a
  schedule.
- In `package.json` scripts call the DESIGN.md checker as `designmd`, not
  `design.md`. The `.md` suffix breaks command resolution on Windows.

## Commands

```powershell
pnpm dev                                    # local development in one terminal: database, migrations, api, queue loop, web
uv sync --all-packages                      # install all Python members
pnpm install                                # install all JavaScript members
uv run --package coverage-db alembic upgrade head
uv run --package coverage-api uvicorn coverage_api.main:app --reload
uv run --package coverage-api python -m coverage_api.manage process-loop   # local queue processing
pnpm --filter web dev
infra\dev\start-demo.ps1                    # the Windows presentation
uv run pytest                               # all Python tests
uv run ruff check . ; uv run ruff format --check . ; uv run mypy .
pnpm -r lint ; pnpm -r typecheck ; pnpm --filter web test
pnpm --filter web e2e                       # Playwright
pnpm design:lint                            # designmd lint docs/DESIGN.md
```

Run the checks for every member you touched before you say a task is done. If
a check fails, fix the cause; do not skip, silence or delete the test.

## Domain rules that must not be broken

- The specification under test is the draft "AFF4-L Standard v1.0-ALPHA",
  Revision 1, September 2026. Record this revision in every run manifest.
- Primary metadata is `information.turtle`. Its digests live in
  `information.turtle.hashes` as Turtle triples typed `aff4:SHA256` or
  `aff4:SHA512`. Secondary stores such as `information.turtle.2` are linked
  with `aff4l:imports` and their digests are recorded in the primary store.
- The optional signature is X.509 in PEM: `information.turtle.sig` with the
  chain in `information.turtle.cer`. The draft does not fix the content form
  of `.sig`, so the reference verifier accepts both detached CMS and a raw
  signature, and every run records which form was used.
- cryptography 50 can create detached PKCS#7 signatures but cannot verify
  them. Verify with `openssl cms -verify -binary -inform PEM` through a
  subprocess with an argument list, never a shell string.
- Third-party verifiers are objects under test. Never patch, fork or wrap
  them in a way that changes their verdict.
- A result is exactly one of `detected`, `missed`, `error`, `not_supported`.
  The precise definitions are in `docs/PRD.md`. Never infer a result; record
  what the verifier reported. The only exception is the baseline run (M12):
  it records the verdict `valid`, `invalid` or `error` instead, is excluded
  from coverage fractions and gates the verifier's other runs
  (`docs/adr/0002-baseline-verdict.md`).
- Never read a container by extracting it to disk. Read ZIP members in memory
  with the size, count and ratio limits from `docs/PRD.md`.
- Never fabricate research results, digests or verifier output in code, seeds,
  tests or documents. Fixtures are generated by the builder and labeled as
  fixtures.

## Security rules

- Every database row that belongs to a user is filtered by owner in the
  query, not after it. Add a test for cross-user access on every new endpoint.
- Sessions are server-side. Cookies are `HttpOnly`, `Secure`, `SameSite=Lax`.
  State-changing requests need the CSRF header. The web and the api share one
  origin on Vercel; no CORS.
- Accounts are local: a username and a password, no email and no third-party
  sign-in (`docs/adr/0007-local-accounts.md`). Passwords are hashed with
  Argon2id via cryptography (`coverage_db.credentials`) and are never logged,
  stored or echoed in plain text: not in responses (validation errors
  included), audit events, manifests or command-line arguments. Admins are set
  only with `manage set-admin`.
- Supabase: the api function connects through the transaction pooler
  (port 6543) with psycopg prepared statements disabled; migrations, backups
  and restores use the session pooler (port 5432). The lab's tables and the
  Procrastinate queue live in the `coverage` schema, which the Supabase Data
  API must not expose.
- Storage: one private bucket. Only the api holds the Storage key; browsers
  get short-lived signed URLs for one upload or download of their own object.
  Uploads never pass through the function.
- No secrets in the repository. Configuration comes from environment
  variables through pydantic-settings; `.env` is git-ignored. Secrets are
  never passed to verifier subprocesses.
- Verifier subprocesses run with an argument list, a timeout, a minimal
  environment and a fresh temporary directory. There is no network isolation
  on Vercel; only the reference verifier and OpenSSL run in the service
  (`docs/adr/0006-run-execution.md`).
- The internal endpoints called by `pg_cron` require a secret header.
- Log events, never file contents, tokens, passwords or usernames.

## Web UI

`docs/DESIGN.md` is the source of truth for the look. Export its tokens with
`designmd export --format css-tailwind docs/DESIGN.md` and use the generated
theme;
do not hard-code colors, fonts or radii. The signal color is reserved for
"Missed", "Mismatch" and "Invalid". Status is never shown by color alone.

## Working style

- Make the smallest change that fully solves the task; no speculative
  abstractions, no unused configuration.
- Write the test with the change. Core logic needs unit tests; each endpoint
  needs an authorization test; each page needs one Playwright path.
- Database changes always come with an Alembic migration.
- Record a decision that changes architecture as a short ADR in `docs/adr/`.
- If `docs/PRD.md` and a request disagree, or a fact about a third-party
  verifier is unknown, stop and ask. Do not guess.
