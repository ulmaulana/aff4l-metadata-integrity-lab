# ADR 0008: Docker Compose as an optional local setup

Status: accepted by the project owner, 2026-12-08 (amends the "no Docker" rule
of the PRD and of ADR 0004)

## Context

The project began with a rule that Docker is used nowhere (decision of
2026-11-27): not in development, CI or production. A teammate then contributed
a Docker Compose setup (commit `cbad755`), which was merged into the
`feature/local-accounts-and-sidebar` branch on 2026-12-08. It lets someone
without a local PostgreSQL 17, Python and Node.js toolchain start the whole lab
with one command. The owner decided to keep it and to change the rules so the
documents no longer forbid it.

What the setup contains:

- `docker-compose.yml` with five services: `db` (`postgres:17-alpine`, port
  5432, creates the `coverage` database and, through
  `infra/docker/init-db.sql`, the `coverage_test` database), `migrate`
  (runs `alembic upgrade head` and `python -m coverage_api.manage seed-demo`,
  then exits), `api` (uvicorn on port 8000, with a health check on
  `/api/health`), `worker` (`python -m coverage_api.manage process-loop`, the
  same batch loop as the native setup) and `web` (the Vite dev server on port
  4173, proxying `/api` to the api so web and api share one origin).
- `infra/docker/api.Dockerfile` (Python 3.13, uv 0.11.21, the Debian `openssl`
  package) and `infra/docker/web.Dockerfile` (Node.js 24, pnpm 10.19.0;
  packages are installed with `--frozen-lockfile --ignore-scripts` and checked
  with `pnpm deps:check`).
- `.dockerignore`.
- Storage uses the local backend in a named volume; the database uses a named
  volume. The credentials in the file are fixed local-only values.

## Decision

1. Docker Compose is an optional way to run the lab on a developer machine. It
   is allowed only through `docker-compose.yml`, `.dockerignore` and
   `infra/docker/`. Nothing requires it: the native setup remains fully
   supported.
2. Docker is not used in CI (`infra/ci/ci.sh`), in production (Vercel and
   Supabase, ADR 0005) or for the Windows presentation
   (`infra\dev\start-demo.ps1`), which stay native.
3. Container images are not a deployment target. No image is published, no
   registry is used and no orchestration beyond the one Compose file is added.
   Redis, Celery and Kubernetes remain forbidden.
4. The verifiers still run inside the api process (ADR 0006), and a container
   is not a verifier sandbox: runs stay recorded as not sandboxed.

## Consequences

- There are two supported local setups, native and Docker Compose. A change to
  required environment variables, ports, migrations, seeding or the queue loop
  must be made in both, and the README must keep describing both.
- The presentation and CI do not depend on Docker, so a machine without it can
  run everything that is graded or deployed.
- The Compose file uses fixed development credentials and an internal secret.
  They are acceptable only because the database and api are meant for the
  local machine; the file must never be used for a public host.
- The web container bind-mounts source files for live reload and runs the dev
  server, so it is not a production web image.
- ADR 0004 and ADR 0005 are not rewritten; ADR 0004 carries a dated note.
