# AFF4-L Coverage Lab

Web application and command-line toolkit for the cryptography course project **"Evaluasi Cakupan
Verifikasi Hash dan Tanda Tangan Digital pada Metadata Kontainer Bukti AFF4-L v1.0 Alpha"**.

AFF4-L Coverage Lab builds reference AFF4-L v1.0 Alpha evidence containers, applies controlled
single-element metadata mutations (`M1` to `M12`), runs or imports verifier results against each
mutated container, and renders a per-verifier coverage matrix and metadata diff view.

Accounts are local: a username and a password, no email and no third-party sign-in
(`docs/adr/0007-local-accounts.md`). Working rules for contributors are in `CLAUDE.md`.

## Repository layout

```text
apps/
  web/        React 19 + TypeScript 6 + Vite 8 + Tailwind CSS 4 single-page app
  api/        FastAPI HTTP service, batch queue processor, and management commands
  cli/        Typer CLI for offline container builds, mutations, and verification
packages/
  core/       Domain library (builder, reference verifier, mutator, adapters, coverage)
  db/         SQLModel models and Alembic migrations for PostgreSQL 17
  api-types/  TypeScript types generated from apps/api/openapi.json
tools/
  aff4-forensic-harness/  Rust CLI wrapper around the aff4-forensic 0.1.2 crate
infra/        Vercel, Supabase, Docker, CI, backup, and Windows presentation scripts
docs/         PRD, DESIGN, research notes, test protocol, ADRs, and operations guides
```

## Quick start

### Option 1: Docker Compose

Requires Docker Desktop (or Docker Engine with Compose v2):

```powershell
docker compose up --build
```

Open `http://localhost:4173` in your browser. The stack starts PostgreSQL 17, runs Alembic
migrations and seeds the demonstration run set, starts the FastAPI service (`:8000`) and background
batch processor, and serves the web interface (`:4173`) with `/api` proxied on one origin.

Stop the stack:

```powershell
docker compose down
```

### Option 2: Native local setup (without Docker)

#### Prerequisites

- Python 3.13 and `uv` 0.11.21
- Node.js 24 LTS (`24.21+`) and `pnpm` 10.19
- PostgreSQL 17 (`postgresql-x64-17`)
- OpenSSL 3.0 CLI (`openssl` on `PATH`, or set `COVERAGE_OPENSSL`)
- Rust 1.87 (only needed to build or test `tools/aff4-forensic-harness`)

#### First-time setup

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\setup-database.ps1
Copy-Item .env.example .env
# Edit .env: database URLs, COVERAGE_PUBLIC_URL and the internal secret.
```

#### Development: one terminal

```powershell
pnpm dev
```

`pnpm dev` (`infra/dev/dev.mjs`) checks the lockfile against the npm denylist, installs missing
dependencies, applies the migrations, starts the api, the queue loop and the Vite dev server on the
port of `COVERAGE_PUBLIC_URL`, seeds the demonstration run set if there is none and opens
`http://localhost:4173`. Ctrl+C stops everything except the database.

Register an account in the web app, then give it the admin role on the command line:

```powershell
uv run --package coverage-api python -m coverage_api.manage set-admin <username>
```

#### Presentation: production build

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -OpenBrowser
```

Stop all processes:

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Stop
```

See `docs/operations/windows-demo.md` for full configuration details.

## Testing and verification

### Python

Set `COVERAGE_TEST_DATABASE_URL` to a dedicated PostgreSQL 17 test database before running the full
suite:

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest
```

### OpenAPI schema and TypeScript types

```powershell
uv run --package coverage-api python -m coverage_api.openapi apps/api/openapi.json
pnpm --filter @coverage/api-types generate
```

### Web

```powershell
node infra/vercel/vercel-config.mjs --check-committed
pnpm design:lint
pnpm --filter web theme:check
pnpm -r lint
pnpm -r typecheck
pnpm --filter web test
pnpm --filter web e2e
pnpm format:check
```

### Rust harness

```powershell
cargo build --manifest-path tools/aff4-forensic-harness/Cargo.toml --locked --release
cargo test --manifest-path tools/aff4-forensic-harness/Cargo.toml --locked
```

## Documentation

- `CLAUDE.md`: how to work in the repository (layout rules, stack, domain and security rules)
- `docs/PRD.md`: product requirements and functional scope
- `docs/DESIGN.md`: visual design tokens and component guidelines
- `docs/research-notes.md`: AFF4-L specification notes and mutation analysis
- `docs/test-protocol.md`: experimental protocol (`M1` to `M12`)
- `docs/adr/`: architecture decision records (`0001` to `0007`)
- `docs/operations/windows-demo.md`: local Windows setup and presentation runbook
- `docs/operations/deployment.md`: Vercel and Supabase production deployment
- `docs/operations/backup-and-restore.md`: backup and restore procedures
- `docs/verifiers/README.md`: external verifier documentation and capability tables
