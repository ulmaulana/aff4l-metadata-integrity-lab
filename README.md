# AFF4-L Coverage Lab

Web application and command-line toolkit for the cryptography course project **"Evaluasi Cakupan
Verifikasi Hash dan Tanda Tangan Digital pada Metadata Kontainer Bukti AFF4-L v1.0 Alpha"**.

AFF4-L Coverage Lab builds reference AFF4-L v1.0 Alpha evidence containers, applies controlled
single-element metadata mutations (`M1`–`M12`), runs or imports verifier results against each
mutated container, and renders a per-verifier coverage matrix and metadata diff view.

## Repository layout

```text
apps/
  web/        React 19 + TypeScript 6 + Vite 8 + Tailwind CSS 4 single-page app
  api/        FastAPI HTTP service, batch queue processor, and management CLI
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

#### One-command Windows startup

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\setup-database.ps1
Copy-Item .env.example .env
# Edit .env with database URLs, internal secret, and optional OAuth credentials.

powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -OpenBrowser
```

Stop all processes:

```powershell
powershell -ExecutionPolicy Bypass -File infra\dev\start-demo.ps1 -Stop
```

See `docs/operations/windows-demo.md` for full configuration details.

#### Manual startup (3 terminals)

1. Install dependencies, run migrations, and seed the demonstration run set:

   ```powershell
   uv sync --all-packages --locked
   pnpm install --frozen-lockfile --ignore-scripts
   pnpm deps:check
   uv run --package coverage-db alembic upgrade head
   uv run --package coverage-api python -m coverage_api.manage seed-demo
   ```

2. Run each service in a separate PowerShell terminal:

   ```powershell
   # Terminal 1 — FastAPI backend (http://127.0.0.1:8000)
   uv run --package coverage-api uvicorn coverage_api.main:app --host 127.0.0.1 --port 8000

   # Terminal 2 — Batch queue processor
   uv run --package coverage-api python -m coverage_api.manage process-loop

   # Terminal 3 — Web preview (http://localhost:4173)
   pnpm --filter web build
   pnpm --filter web preview --host 127.0.0.1 --port 4173
   ```

   For live-reloading development, run `pnpm --filter web dev` (`http://localhost:5173`) and set
   `COVERAGE_PUBLIC_URL=http://localhost:5173` in `.env`.

## Testing and verification

### Python

Set `COVERAGE_TEST_DATABASE_URL` to a dedicated PostgreSQL 17 test database before running the full
suite:

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run --package coverage-db alembic upgrade head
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
pnpm --filter web build
pnpm format:check
```

### Rust harness

```powershell
cargo build --manifest-path tools/aff4-forensic-harness/Cargo.toml --locked --release
cargo test --manifest-path tools/aff4-forensic-harness/Cargo.toml --locked
```

## Documentation

- `docs/PRD.md` — Product requirements and functional scope
- `docs/DESIGN.md` — Visual design tokens and component guidelines
- `docs/research-notes.md` — AFF4-L specification notes and mutation analysis
- `docs/test-protocol.md` — Experimental protocol (`M1`–`M12`)
- `docs/adr/` — Architecture Decision Records (`0001`–`0006`)
- `docs/operations/windows-demo.md` — Local Windows setup and presentation runbook
- `docs/operations/deployment.md` — Vercel and Supabase production deployment
- `docs/operations/backup-and-restore.md` — Backup and restore procedures
- `docs/verifiers/README.md` — External verifier documentation and capability tables
