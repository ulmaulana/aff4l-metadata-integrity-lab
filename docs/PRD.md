# PRD: AFF4-L Coverage Lab

Product requirements for the application behind the cryptography course
project "Evaluasi Cakupan Verifikasi Hash dan Tanda Tangan Digital pada
Metadata Kontainer Bukti AFF4-L v1.0 Alpha" (Evaluation of hash and digital
signature verification coverage on the metadata of AFF4-L v1.0 Alpha evidence
containers).

Status: approved scope. Last updated 2026-11-29. This file lives at
`docs/PRD.md`. Companion files: `CLAUDE.md` at the repository root (how to
work in the repository) and `docs/DESIGN.md` (how the interface looks).

## 1. Summary

AFF4-L is a ZIP-based container format for logical digital evidence. The
draft "AFF4-L Standard v1.0-ALPHA" (Revision 1, September 2026) adds two
protections for container metadata: a metadata integrity hash and an optional
X.509 signature. The draft does not require a reader to verify either, and it
has no threat model. The open question is whether the tools that claim to
verify AFF4-L containers actually check every metadata element those
protections are meant to cover.

AFF4-L Coverage Lab answers that question by experiment. It builds reference
containers that follow the draft, applies one controlled change ("mutation")
to one metadata element, runs each verifier on the changed container and
records whether the change was detected. The result is a coverage matrix:
mutated element by verifier.

## 2. Goals and non-goals

Goals:

1. Produce a reproducible coverage matrix for SHA-256 and SHA-512 metadata
   hashes and X.509 signatures on AFF4-L v1.0 Alpha metadata.
2. Let anyone on the internet repeat the experiment in a browser, with their
   own account, without installing anything.
3. Make every result traceable: which container, which mutation, which
   verifier and version, which digests, what the verifier printed.
4. Present results neutrally. The product measures; it does not rank tools.

Non-goals:

- It is not a chain of custody system and does not store real case evidence.
- It does not modify, patch or redistribute third-party verifiers.
- It does not propose changes to the AFF4-L standard inside the product.
- It does not test image formats other than AFF4-L v1.0 Alpha. Older AFF4-L
  samples appear only as comparison data.

## 3. Users and scale

| Role | Who | Needs |
| --- | --- | --- |
| Visitor | Anyone, not signed in | Read the public demo run set and the method |
| Researcher | Signed-in user | Build or upload containers, mutate, run, export |
| Examiner | Lecturer or reviewer | Open a shared run set read-only and re-run one run |
| Admin | Project owner | See queue health, verifier status, users and quotas |

The product is public on the internet with many users. The exact number was
not specified, so this PRD assumes the following sizing. Confirm or correct it
before deployment.

- Up to 500 registered accounts, 30 concurrent sessions.
- Up to 5 verifier jobs running at once, queue depth up to 500.
- Hosting on two managed platforms, with no server to run
  (`docs/adr/0005-hosting.md`): Vercel serves the web and runs the api as a
  Python function; Supabase provides PostgreSQL 17, a private Storage bucket
  for container files and `pg_cron` schedules.
- The free plans of both platforms are enough for the course presentation and
  small use. The full sizing above (500 accounts with up to 200 MB of storage
  each) needs paid plans: Supabase's free storage and database size are far
  smaller.

This sizing rules out Redis, Kubernetes, Docker as a deployment target and a
self-managed server. Docker Compose remains only as an optional local setup
(ADR 0008).
Object storage is used only as Supabase Storage for container files. Moving
beyond it needs a new architecture decision.

## 4. Definitions

- **Evidence container:** an AFF4-L ZIP archive with evidence files and
  metadata.
- **Member:** one file inside a container.
- **Primary metadata:** `information.turtle`, RDF in Turtle syntax.
- **Secondary metadata:** an additional store such as `information.turtle.2`,
  linked from the primary store with `aff4l:imports`.
- **Hash file:** `information.turtle.hashes`, Turtle triples holding the
  digest of the primary metadata typed `aff4:SHA256` or `aff4:SHA512`.
- **Signature and chain:** `information.turtle.sig` and
  `information.turtle.cer`, X.509 in PEM.
- **Mutation:** one controlled change to one element of a container.
- **Verifier:** a program that checks a container. The built-in reference
  verifier and each third-party tool are verifiers.
- **Run:** one verifier executed once on one mutated container.
- **Run set:** a named group of runs that produces one coverage matrix.

## 5. Result semantics

Every run ends in exactly one result.

| Result | Meaning |
| --- | --- |
| Detected | The verifier reported the container, or the mutated element, as invalid |
| Missed | The verifier reported the container as valid although it was mutated |
| Error | The verifier crashed, timed out or produced output the adapter cannot parse |
| Not supported | The verifier does not implement the protection that covers this element |

Rules: the unmutated container must be reported valid by a verifier before
its other runs count (baseline run). The baseline run (M12) is the one
exception to the table above: it records the verdict Valid, Invalid or Error,
because "Missed" has no meaning for a container that was not changed. It is
excluded from coverage fractions (`docs/adr/0002-baseline-verdict.md`). "Not
supported" is decided by a documented capability table per verifier version,
not by guessing from output. Coverage for a verifier is detected divided by
supported, shown as a fraction, never as a ranking.

## 6. Features

All features below are required for release.

### F1. Accounts and sign-in

- Sign up and sign in with a username and a password
  (`docs/adr/0007-local-accounts.md`). No email address is collected: the lab
  cannot send email, so it could neither verify one nor use it for a reset.
- Usernames: 3 to 32 characters from `a-z 0-9 _ -`, starting with a letter or
  digit, compared case-insensitively and stored lower-case; a few names
  (`admin`, `root`, `demo`, ...) and the `github-` and `google-` prefixes
  cannot be registered. A display name is optional and defaults to the
  username.
- Passwords: normalized with NFKC, then 10 to 128 characters, not the
  username, no composition rules. Stored only as an Argon2id hash (PHC string;
  19,456 KiB, 2 iterations, 1 lane, 16-byte salt, 32-byte output), verified
  in constant time and rehashed at sign-in when the parameters change.
- Sign-in gives the same answer, after the same work, for an unknown
  username and a wrong password. Failed sign-ins are throttled per username
  and per client address, and registrations per client address (section 9),
  with a temporary 429; no account is ever locked permanently.
- A forgotten password is reset by the operator from the command line
  (`manage reset-password`); there is no self-service reset. The admin role is
  set only from the command line (`manage set-admin`).
- Change password from the account page: it ends every other session.
- Server-side sessions, a new session id at every sign-in, 14 day idle
  expiry, sign out everywhere.
- Account page: usage against quota, export my data, delete my account and
  all its data.
- Acceptance: a user can never read, list or change another user's
  containers, mutations or runs, proven by an automated test per endpoint.

### F2. Reference container builder

- Builds a container from bundled sample files or uploaded files with:
  primary metadata, optional secondary metadata, hash file with SHA-256 and
  SHA-512, optional signature and chain.
- Generates a test certificate chain per container, or accepts an uploaded
  PEM chain and key for signing. Uploaded private keys are used once in
  memory and never stored.
- Signature form is selectable: detached CMS or raw signature.
- Acceptance: a built container is reported valid by the reference verifier
  for every option combination.

### F3. Container upload and inspector

- Upload an existing `.aff4`, `.aff4l` or `.zip` container. The browser sends
  the file straight to a private Supabase Storage bucket through a short-lived
  signed upload URL that the api issues; the api then reads the object into
  memory, validates it under the limits of section 8 and either records it or
  deletes it.
- Inspector shows members with role and size, each verification check with
  its digest and result, the container digest as a 16 by 16 dot grid and the
  Turtle source with line numbers.
- A permanent notice states that real case evidence must not be uploaded.

### F4. Reference verifier

- Recomputes the primary metadata digest for SHA-256 and SHA-512 and compares
  it with the hash file.
- Recomputes each secondary store digest and compares it with the value
  recorded in the primary store.
- Verifies the signature against the chain for both signature forms.
- Reports each check separately as Match or Mismatch, Valid or Invalid.

### F5. Mutation lab

One mutation per mutated container. The catalog:

| Id | Mutation | Element |
| --- | --- | --- |
| M1 | Edit a value in primary metadata | `information.turtle` |
| M2 | Edit primary metadata and recompute the hash file | `information.turtle`, `.hashes` |
| M3 | Edit a value in secondary metadata | `information.turtle.2` |
| M4 | Edit secondary metadata and update its recorded digest | `.2`, `information.turtle` |
| M5 | Edit a digest in the hash file | `information.turtle.hashes` |
| M6 | Remove the hash file | `information.turtle.hashes` |
| M7 | Remove the signature file | `information.turtle.sig` |
| M8 | Replace the signature with one from another key | `information.turtle.sig` |
| M9 | Replace the certificate chain | `information.turtle.cer` |
| M10 | Downgrade: remove SHA-512, keep SHA-256 | `information.turtle.hashes` |
| M11 | Edit an evidence file (control) | evidence member |
| M12 | No change (baseline) | none |

- The user picks the target field and new value where the mutation edits a
  value. Each mutation is stored as a recipe so it can be replayed.
- Acceptance: the mutated container differs from the source in exactly the
  listed elements, proven by a byte-level member comparison in tests.

### F6. Verifier adapters

Each verifier sits behind an adapter with a declared capability table.

| Verifier | Mode | Notes |
| --- | --- | --- |
| Reference verifier | Automated, in the service | Built in |
| factum-rs 2.6.0 | Manual | From source: no headless verification path in 2.6.0 (`docs/verifiers/factum-rs-2.6.0.md`); direct test pending |
| aff4-forensic 0.1 | Automated through a small Rust harness, run by the CLI outside the service and imported | Confirmed by direct test on 2026-12-02: checks `aff4:ImageStream` hashes only and cannot open AFF4-L logical containers; the harness exits 3 with `not a valid AFF4 image: no aff4:ImageStream found in metadata` on the CMS and raw reference baselines (`docs/verifiers/aff4-forensic-0.1.2.md`) |
| Gemino 2.11.0 | Manual | Graphical tool for macOS and Windows; uses `container.hashes` in JSON |

- The reference verifier runs inside the service. The aff4-forensic harness
  is not deployed to the service (ADR 0006): the CLI runs it on Linux (CI or
  any machine with the harness), and its manifests are imported into the run
  set by the run set's owner, or by an admin for the public demo run set. The
  api accepts an imported manifest only when its recipe digest,
  source digest and mutated container digest match the run set's own
  mutation, and marks the run as imported everywhere it appears.
- Manual adapters give the user the mutated container to download, then a
  form to record the verdict, the tool version and a screenshot or log.
  Manual results are marked as manually recorded everywhere they appear.
- pyaff4 is excluded because it cannot read v1.0 containers.

### F7. Runs and job queue

- Starting a mutation with N verifiers creates N runs. Automated runs enter
  the queue; the page updates as each finishes.
- The queue lives in PostgreSQL (Procrastinate). There is no resident worker
  process (ADR 0006): queued runs are processed in short batches by the api,
  triggered every minute by a Supabase `pg_cron` schedule and, while a run
  set page is open, by that page. At most 5 runs execute at once across all
  users; a run whose batch was cut off is retried once and otherwise ends as
  Error.
- Each run stores a manifest: specification revision, container digest,
  mutation recipe, verifier name and version, OpenSSL version, command,
  exit code, captured output (truncated at 64 KB), duration and result.
- Runs page: filter by result, verifier and mutation; a time-ordered run
  strip; expandable detail; re-run.

### F8. Coverage matrix

- Rows are mutations, columns are verifiers, one status mark per cell, a
  "detected / supported" fraction per verifier and totals.
- Switch between SHA-256 and SHA-512 and between signature forms.
- A cell opens its run. A run set can be shared by link as read-only. When
  the owner allows it, a signed-in examiner may re-run an automated run once
  per run and link; the re-run is shown in the shared view next to the
  original and never replaces the owner's matrix cell or baseline. Examiners
  cannot record manual results or upload evidence.

### F9. Metadata diff

- Line diff of any metadata member between source and mutated container.
- Hash impact: recorded and recomputed digests as dot grids with differing
  bits highlighted and the count of differing bits.

### F10. Export and reproducibility

- Export a run set as CSV and as JSON with all manifests.
- Download any reference or mutated container.
- The same recipe on the same source always yields a byte-identical mutated
  container (fixed timestamps and member order).

### F11. Public demo run set

- A read-only run set built from bundled sample files, visible without
  signing in, clearly labeled as demonstration data.

### F12. Admin

- Queue depth and failures, verifier adapter health, user list with quota
  use, ability to suspend an account and delete its data, audit log viewer,
  and the import of run manifests produced outside the service (F6).

### F13. Command-line tool

- Build, verify, mutate and run from a terminal using the same core library,
  with CSV and JSON output. Used for the research write-up and in CI.

## 7. Architecture

```
Browser -> https://<project>.vercel.app (or a custom domain), one origin
             /            static web build (apps/web)
             /api/*       api: FastAPI as a Vercel Python function
                            -> packages/core (reference verifier, OpenSSL CLI)
                            -> Supabase PostgreSQL 17  (transaction pooler)
                            -> Supabase Storage, private bucket "containers"
Browser -- signed upload URL --> Supabase Storage   (uploads never pass Vercel)
Supabase pg_cron -- every minute --> /api/internal/process   (queued runs)
                 -- hourly       --> /api/internal/maintenance (retention, deletion)
GitHub Actions   -- nightly      --> pg_dump through the session pooler, encrypted
CLI (Linux, CI)  -- aff4-forensic harness runs --> manifests imported by the owner
```

- Monorepo: `apps/web`, `apps/api`, `apps/cli`, `packages/core`,
  `packages/db`, `packages/api-types`, `tools/aff4-forensic-harness`,
  `infra`, `docs`. There is no separate worker app: queue processing is part
  of the api (ADR 0006). Layout rules are in `CLAUDE.md`.
- Stateful parts: Supabase PostgreSQL (rows, sessions, the Procrastinate
  queue) and the Supabase Storage bucket (container files, manual-run
  evidence). The function itself keeps nothing between invocations.
- Development on Windows 11. The course presentation is a demonstration on
  Windows 11 as well (`docs/operations/windows-demo.md`): the api with
  Uvicorn, the web preview, the local PostgreSQL 17 service and a local
  directory in place of Supabase Storage, with a local loop in place of
  `pg_cron`.
- Production hosting (`docs/adr/0005-hosting.md`):
  - **Vercel** serves the web and runs the api. The browser talks to one
    origin, so the session cookie is first-party and no CORS is needed.
  - **Supabase** provides PostgreSQL 17, Storage and `pg_cron`. The function
    connects through the transaction pooler (port 6543) with prepared
    statements disabled, as Supabase recommends for serverless clients;
    migrations and backups use the session pooler (port 5432). Tables live in
    the `coverage` schema, which the Supabase Data API does not expose.
- Runs execute inside the api function without host isolation; ADR 0006
  records this accepted risk and its mitigations.
- Docker is not used in CI, the demonstration or production. Docker Compose is
  an optional local development setup (ADR 0008).

### Tech stack (versions checked 2026-11-27)

| Layer | Choice |
| --- | --- |
| Core | Python 3.13, `zipfile`, `hashlib`, rdflib 7.6, cryptography 50, OpenSSL 3.0 CLI |
| API | FastAPI 0.165, Uvicorn 0.54, Pydantic 2.14, pydantic-settings 2.16, httpx; Argon2id password hashes from cryptography 50 |
| Data | PostgreSQL 17 (Supabase in production), psycopg 3.3, SQLModel 0.0.50, Alembic 1.20 |
| Jobs | Procrastinate 3.12 |
| CLI | Typer 0.29 |
| Web | Node.js 24 LTS, React 19, TypeScript 6.0, Vite 8, Tailwind CSS 4, shadcn/ui, TanStack Query 5, TanStack Table 9, ECharts 6, React Router 8 |
| Quality | pytest 9, Ruff 0.17, mypy 2.4, Vitest 5, Playwright 1.65, ESLint 10, Prettier 3 |
| Packaging | uv 0.11.21, pnpm 10.19 |
| Deployment | Vercel (web and the api as a Python 3.13 function), Supabase (PostgreSQL 17, Storage, `pg_cron`), GitHub Actions (CI and nightly backups) |

The packaging and runtime versions match the development machine (Windows 11:
uv 0.11.21, Node.js 24.21, pnpm 10.19, OpenSSL 3.0.18 from Anaconda,
PostgreSQL 17 as the Windows service `postgresql-x64-17`). Vercel builds with
Node.js 24, pnpm 10.19 and Python 3.13; Supabase runs PostgreSQL 17. Supabase
Storage is reached with httpx through its REST API, without a Supabase SDK.

CMS signatures are verified with the OpenSSL command line because
cryptography 50 has no PKCS#7 verification function.

### Data model

`user` (username, display name, Argon2id password hash, admin and system
flags), `session`, `container` (owner, digest, path, size, origin),
`mutation` (source container, recipe, mutated container), `verifier`
(name, version, mode, capability table), `run_set`, `run` (manifest and
result), `share_link`, `audit_event`. Every user-owned table carries
`owner_id` with an index.

## 8. Security and privacy requirements

- Uploads: at most 25 MB per container. A container is read in memory only
  and rejected if it has more than 2,000 members, more than 200 MB
  uncompressed, a compression ratio above 100, a compression method other
  than Stored or Deflate, or a Turtle store above 1 MB. Member names are never
  used as file system paths.
- Turtle parsing never fetches remote resources.
- Verifier subprocesses: argument list (no shell), 60 second timeout, a
  minimal environment without secrets, a fresh temporary directory removed
  afterwards, and the input size limits above. Network isolation and a
  separate user are not available inside a Vercel function; ADR 0006 records
  this accepted risk. Only the reference verifier and the OpenSSL command line
  run in the service; every manifest records `sandboxed: false`.
- Sessions in PostgreSQL; cookies `HttpOnly`, `Secure`, `SameSite=Lax`; CSRF
  header and Origin check on state-changing requests (registration and
  sign-in, which have no session yet, use a double-submit CSRF cookie); a new
  session id at every sign-in; strict Content Security Policy; HTTPS only.
  Web and api share one origin.
- Passwords are hashed with Argon2id and never logged, stored in plain text,
  written to the audit log or returned in any response, validation errors
  included. A failed sign-in is audited without the username tried. Accounts
  are created by registration; admins are named only from the command line.
- The Supabase Data API must not expose the lab's tables: they live in the
  `coverage` schema, which is not in the Data API's exposed schemas, and the
  database role the lab uses is not one Supabase hands to anonymous clients.
- The Storage bucket is private. Only the api holds the key that can read or
  write it; the browser gets short-lived signed URLs for one upload or one
  download of the user's own objects.
- The internal endpoints that `pg_cron` calls require a secret header and are
  not reachable with a user session.
- Stored personal data: username and display name. Nothing else (the
  password is kept only as its Argon2id hash). Account deletion removes rows
  and files within 24 hours. Each deletion is also written to an erasure
  ledger in Storage (only a keyed HMAC-SHA256 of the account's immutable
  identity, its id and creation time, and the time of the request), which
  survives a database restore; the maintenance task deletes again any
  restored account listed there, and ledger entries are dropped after 8 days,
  once no backup can still hold the account.
- Uploaded containers are private to their owner and deleted after 14 days.
- Audit log for sign-in, upload, run, share, export and delete.
- Dependencies are locked; CI fails on known vulnerabilities.

## 9. Quotas

| Limit | Value |
| --- | --- |
| Storage per user | 200 MB |
| Runs per user per day | 200 |
| Queued jobs per user at once | 20 |
| Requests per IP | 120 per minute |
| Registrations per IP (IPv6: per /64) | 5 per clock hour |
| Failed sign-ins per username | 10 per 15 minutes |
| Failed sign-ins per IP (IPv6: per /64) | 30 per 15 minutes |

The sign-in limits also count wrong current passwords at a password change.
Over a limit, requests get 429 with `Retry-After` until the window ends.

## 10. Quality requirements

- Coverage matrix of 12 by 4 renders in under 1 second after data arrives.
- An automated run on a 25 MB container finishes within 60 seconds.
- Interface meets WCAG 2.2 AA; status is never shown by color alone.
- Works in current Chrome, Edge, Firefox and Safari, down to 360 px width.
- Unit tests for every function in `packages/core`; an authorization test for
  every endpoint; one Playwright path per page; CI runs on every push.
- Nightly PostgreSQL dump kept for 7 days; restore procedure documented and
  tested. A scheduled GitHub Actions workflow takes the dump from Supabase
  with `pg_dump` through the session pooler, encrypts it and keeps it as a
  workflow artifact for 7 days; the restore drill runs in CI. Container files
  in Storage are not backed up: uploads expire after 14 days anyway, and a
  lost built or mutated container has to be built or mutated again, while its
  digests, recipe and run manifests stay in the database.
- Health endpoint and structured JSON logs without personal data.

## 11. Build order

All phases are required. The order only reduces risk.

1. `packages/core`: builder, reference verifier, mutations M1 to M12, CLI.
2. `packages/db`, `apps/api`: accounts, containers, mutations, run sets.
3. Queue processing in `apps/api`, automated adapters, manifests, manifest
   import, Storage, schedules.
4. `apps/web`: all pages from `docs/DESIGN.md`, sharing, export.
5. Manual adapter flow, admin, public demo run set.
6. Hardening: limits, audit, backups, load test at the sizing in section 3.

## 12. Open items

These are unknown today and must be settled by direct testing, not assumed.

- Whether factum-rs 2.6.0 can verify a container without its graphical
  interface, and what it prints.
- Which protections factum-rs 2.6.0 and Gemino 2.11.0 implement for the
  draft (their capability tables). The aff4-forensic 0.1.2 table was confirmed
  by direct test on 2026-12-02.
- Behaviour of `openssl cms -verify` on OpenSSL 4; it has been tried on
  OpenSSL 3.0 only.
- Whether official v1.0 reference images have been published. On 2026-11-14
  the official repository held only deprecated samples.
- The exact user count behind "many users" (section 3).
- Whether the Vercel Python runtime provides the `openssl` command line. If
  it does not, a Linux OpenSSL 3.0 binary is bundled with the function; the
  run manifests record whichever version runs. A probe function settles this
  (`docs/operations/deployment.md`).
- Whether Procrastinate's batch processing works through Supabase's
  transaction pooler (no LISTEN/NOTIFY, prepared statements disabled), to be
  confirmed against a real Supabase project.

Settled on 2026-11-29:

- Accounts are local, with a username and an Argon2id-hashed password; GitHub
  and Google sign-in are removed and no email is collected (ADR 0007).

Settled on 2026-11-27:

- The development machine has OpenSSL 3.0.18 from Anaconda and PostgreSQL
  17 installed natively. It has no Rust toolchain, so the aff4-forensic
  harness is built with cargo in CI.
- Docker is not used in CI, the demonstration or production (decision of
  2026-11-27). Docker Compose is allowed as an optional local setup (decision
  of 2026-12-08, ADR 0008).
- Hosting is Vercel plus Supabase only, with no self-managed server; the
  course presentation runs on Windows (ADR 0005).
- Newer verifier releases exist (factum-rs 2.8.0, aff4-forensic 0.2.0). The
  experiment keeps the versions named in F6 (factum-rs 2.6.0, aff4-forensic
  0.1.x); adding a version means adding its own capability table.
