# Backup and restore

PRD section 10 requires a nightly PostgreSQL dump kept for 7 days, a
documented restore procedure and a restore drill in CI. This document covers
all three and records the drills that have been run.

## 1. What is backed up

| Data | Backed up | How |
| --- | --- | --- |
| Schema `coverage` on Supabase: users, sessions, containers' metadata and digests, mutations and recipes, run sets, runs and manifests, share links, the audit log, the Procrastinate queue, the Alembic revision | Yes | `.github/workflows/backup.yml`, nightly |
| Container files and manual-run evidence in Supabase Storage | No | PRD section 10: uploads expire after 14 days, and a built or mutated container can be built or mutated again from its recipe; its digests, recipe and manifests stay in the dump |
| Secrets (Vercel environment variables, Supabase Vault) | No | Keep them in the owner's password manager |

**Deleted accounts.** A dump taken before an account was deleted still holds
that account's rows for as long as the dump exists: up to 7 days, the
artifact retention. Restoring such a dump brings the account back, so every
restore is followed by:

```powershell
uv run --locked --package coverage-api python -m coverage_api.manage purge-deleted-accounts
```

with `COVERAGE_DATABASE_URL` pointing at the restored database and the
Storage settings pointing at the live bucket. A dump taken before a deletion
was requested holds no record of that request, so every deletion is also
written to an erasure ledger in Storage (prefix `erasure-ledger/`, one object
per account named by an HMAC-SHA256 of the account's immutable identity
`user:<id>:<created_at>`, with a key derived from `COVERAGE_INTERNAL_SECRET`,
and holding only the request time). A restored row has the same id and
creation time, so it matches its entry; a later account that took over a
freed username, or even a freed id, never does. The ledger is not part of the
dump and survives the restore; the command, and the hourly maintenance,
delete every restored account listed in it. Ledger entries are removed after
8 days, when no kept dump can still hold the account. Never share a dump: it
can contain personal data of deleted accounts for up to 7 days, and the
Argon2id hashes of every account's password.

Entries written before migration 0004 (local accounts, ADR 0007) were named
by `provider:subject` and match no account after it. For the first 8 days
after the upgrade to 0004, restore only a dump taken after the upgrade:
an older dump would bring back accounts deleted before it, and the ledger
could not find them.

**Rotating `COVERAGE_INTERNAL_SECRET`** orphans the ledger entries written
under the old value: a restore would no longer find those accounts. Rotate it
only when no account deletion was requested in the last 8 days (the
`erasure-ledger/` prefix in the bucket is empty), and change the Vault secret
`coverage_internal_secret` (`deployment.md`, section 3, step 4) and the Vercel
variable (section 4) in the same step, or the scheduled calls are refused.

## 2. The nightly backup

`.github/workflows/backup.yml` runs at 02:41 UTC every night and on demand
(Actions > backup > Run workflow). It:

1. installs the PostgreSQL 17 client tools from the PGDG apt repository after
   checking that the signing key file holds exactly one primary key with the
   pinned fingerprint `B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8`;
2. runs `infra/backup/backup.sh`: `pg_dump --format=custom --schema=coverage`
   through Supabase's session pooler (the workflow refuses port 6543),
   streamed through `gpg --symmetric --cipher-algo AES256`, so no unencrypted
   copy touches the runner's disk; it then decrypts the file in a pipe and
   lists it with `pg_restore --list`, and fails if the archive is unreadable
   or holds no table;
3. uploads the encrypted file as an artifact with `retention-days: 7`;
4. fails the run on any error. GitHub sends a notification for a failed
   scheduled run; check Actions > backup after any missed night.

Repository secrets (Settings > Secrets and variables > Actions):

| Secret | Value |
| --- | --- |
| `COVERAGE_BACKUP_DATABASE_URL` | `postgresql://coverage_app.<project-ref>@<pooler-host>:5432/postgres?sslmode=require` (no password in the URL) |
| `COVERAGE_BACKUP_PASSWORD` | the `coverage_app` password |
| `COVERAGE_BACKUP_PASSPHRASE` | a long random passphrase; keep a copy outside GitHub, or no dump can be decrypted |

The passphrase reaches `gpg` through a pipe (`--passphrase-file` with process
substitution), never on a command line or in a file, and GitHub masks secret
values in the log. The log lines of `backup.sh` are JSON events with the file
name, size and table count only.

## 3. Download and decrypt

Download from the run page (Actions > backup > the run > Artifacts), or with
the GitHub CLI (PowerShell):

```powershell
gh run list --workflow backup.yml --limit 7
gh run download <run-id> --dir backups
```

The artifact holds one `coverage-<UTC timestamp>.dump.gpg`. `restore.sh`
decrypts it in a pipe when `COVERAGE_BACKUP_PASSPHRASE` is set; to decrypt it
by hand, `gpg --output coverage.dump --decrypt coverage-<stamp>.dump.gpg`
prompts for the passphrase. Delete decrypted copies after use.

## 4. Restore

`infra/backup/restore.sh <archive> <target-database-url>` (bash; on Windows
it runs in Git Bash, called from PowerShell as below). It:

- refuses a target that already contains any schema the archive creates, so
  it can never overwrite the live schema;
- in create mode (`COVERAGE_RESTORE_CREATE=1`) creates the target database
  and drops it again if anything fails;
- restores in one transaction with `--exit-on-error`, so a failed restore
  leaves nothing behind;
- checks the result: the restored tables must be exactly the archive's tables
  (compared by name; `TABLE DATA` entries are not counted as tables), then
  prints the Alembic revision and the total row count. It never prints row
  data.

Pass passwords through `PGPASSWORD` (or a `pgpass` file), not in the URL, so
they do not appear on any command line.

### 4a. Into a local database (inspection, drill)

PowerShell, on the Windows machine with the local PostgreSQL 17 service. The
target is a new database; the development database is never touched. The
restore runs as the PostgreSQL superuser, whose password you type:

```powershell
$bash = 'C:\Program Files\Git\bin\bash.exe'
$env:COVERAGE_PG_BIN = '/c/Program Files/PostgreSQL/17/bin'
$env:COVERAGE_RESTORE_CREATE = '1'
$env:COVERAGE_BACKUP_PASSPHRASE = [System.Net.NetworkCredential]::new('', (Read-Host -AsSecureString 'Backup passphrase')).Password
$env:PGPASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host -AsSecureString 'postgres password')).Password
& $bash infra/backup/restore.sh 'backups/coverage-20261128T024133Z.dump.gpg' 'postgresql://postgres@127.0.0.1:5432/coverage_restore_20261128'
Remove-Item Env:PGPASSWORD, Env:COVERAGE_BACKUP_PASSPHRASE, Env:COVERAGE_RESTORE_CREATE
```

Drop the database when done:
`& 'C:\Program Files\PostgreSQL\17\bin\dropdb.exe' --host 127.0.0.1 --username postgres coverage_restore_20261128`.

### 4b. Into Supabase

The restore creates the `coverage` schema and gives every object to
`coverage_app`, as in the dump. It runs as `postgres` through the session
pooler, which needs temporary membership in the lab role.

1. **Target.** Either a new Supabase project (run `infra/supabase/01-role.sql`
   and `\password coverage_app` there first), or the same project after moving
   the damaged schema out of the way (SQL editor, as `postgres`):

   ```sql
   alter schema coverage rename to coverage_damaged_20261128;
   ```

2. **Stop traffic.** In Supabase, deactivate the two schedules
   (`select cron.alter_job(jobid, active := false) from cron.job where jobname like 'coverage-%';`)
   so no batch runs against a half-restored schema.
3. **Restore** (PowerShell):

   ```sql
   -- SQL editor, as postgres: allow the restore to assign objects to the lab role
   grant coverage_app to postgres;
   ```

   ```powershell
   $bash = 'C:\Program Files\Git\bin\bash.exe'
   $env:COVERAGE_PG_BIN = '/c/Program Files/PostgreSQL/17/bin'
   $env:COVERAGE_BACKUP_PASSPHRASE = [System.Net.NetworkCredential]::new('', (Read-Host -AsSecureString 'Backup passphrase')).Password
   $env:PGPASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host -AsSecureString 'Supabase postgres password')).Password
   & $bash infra/backup/restore.sh 'backups/coverage-20261128T024133Z.dump.gpg' 'postgresql://postgres.<project-ref>@<pooler-host>:5432/postgres?sslmode=require'
   Remove-Item Env:PGPASSWORD, Env:COVERAGE_BACKUP_PASSPHRASE
   ```

   ```sql
   revoke coverage_app from postgres;
   ```

4. **Re-apply the privileges** with `infra/supabase/02-schema.sql`, and in a
   new project also `03-storage.sql` and `04-schedules.sql`; then run
   `05-verify.sql`.
5. **Purge deleted accounts** (section 1) with the session pooler URL in
   `COVERAGE_DATABASE_URL`.
6. **Resume.** Reactivate the schedules (`active := true`), point Vercel at the
   project if it is a new one (section 4 of `deployment.md`), check
   `GET /api/health`, and drop the damaged schema once the restored data has
   been checked: `drop schema coverage_damaged_20261128 cascade;`.

Container files are not in the dump (section 1): runs whose files are gone
keep their manifests, digests and recipes.

Status: section 4b has not been run against Supabase yet.

## 5. Restore drill in CI

`infra/ci/ci.sh` runs `infra/ci/restore-drill.sh` on every push, after the
Alembic CLI has migrated the CI database: it dumps the CI schema with
`backup.sh` (encrypted with a passphrase made for that run), restores it with
`restore.sh` in create mode into `coverage_restore_drill_<time>_<n>`, compares
the row count of every table with the source, and drops the drill database
whatever the outcome. The CI database is prepared by
`infra/ci/setup-ci-database.sh` with the same `01-role.sql` and
`02-schema.sql` as Supabase.

Status: no CI run has happened yet (the repository has not been pushed). Until
`coverage_db/alembic/env.py` stops running `CREATE SCHEMA` unconditionally,
the Alembic step before the drill fails (`deployment.md`, section 6).

## 6. Drill record

### 2026-11-27, throwaway PostgreSQL 17.5 cluster on the development machine

Setup: `initdb` and `pg_ctl` from `C:\Program Files\PostgreSQL\17\bin`, data
directory in a temporary folder, listening on 127.0.0.1:55440 only; the
Windows service `postgresql-x64-17` was not touched. To imitate Supabase, the
cluster had a non-superuser `postgres` role with CREATEROLE plus `anon`,
`authenticated` and `service_role`. `01-role.sql` and `02-schema.sql` ran as
that `postgres`; the migrations (`uv run --package coverage-db alembic upgrade
head`, revision `0002`, 18 tables) ran as `coverage_app` with a CREATE grant
on the database added for the drill only (the `env.py` blocker above); 25 rows
in `rate_limit_window` and 40 in `audit_event` were inserted as synthetic
drill rows, labelled as such, not real data. The cluster was stopped and
deleted afterwards. Passwords and the passphrase were random, kept in the
temporary folder and never printed.

Backup (Git Bash, `COVERAGE_PG_BIN` set to the PostgreSQL 17 binaries):

```text
$ COVERAGE_BACKUP_DATABASE_URL="postgresql://coverage_app@127.0.0.1:55440/postgres?sslmode=disable" \
    PGPASSWORD=... COVERAGE_BACKUP_PASSPHRASE=... bash infra/backup/backup.sh .../coverage-drill.dump.gpg
{"ts":"2026-11-26T21:01:08Z","level":"info","service":"coverage-backup","event":"backup_started","file":"coverage-drill.dump.gpg","schema":"coverage","encrypted":"yes"}
{"ts":"2026-11-26T21:01:09Z","level":"info","service":"coverage-backup","event":"backup_completed","file":"coverage-drill.dump.gpg","bytes":"16099","tables":"18","seconds":"1"}
```

Restore into a new database (create mode, as the cluster's superuser):

```text
$ PGPASSWORD=... COVERAGE_RESTORE_CREATE=1 COVERAGE_BACKUP_PASSPHRASE=... bash infra/backup/restore.sh \
    .../coverage-drill.dump.gpg "postgresql://drill_admin@127.0.0.1:55440/coverage_backup_drill?sslmode=disable"
restore: reading archive coverage-drill.dump.gpg
restore: archive: 18 tables in schema(s) coverage
restore: creating database coverage_backup_drill
restore: restoring in one transaction
restore: restore finished in 0 s
restore: tables match the archive: 18
restore: alembic revision in coverage: 0002
restore: rows restored: 66 across 18 tables
restore: sanity check passed; coverage_backup_drill holds the restored schema(s) coverage
```

Row counts, source and restored:

```text
postgres: 25 rate_limit_window, 40 audit_event, 0002 revision
coverage_backup_drill: 25 rate_limit_window, 40 audit_event, 0002 revision
```

Refusals and failures, each with exit code 1:

```text
wrong passphrase       gpg: decryption failed: Bad session key
                       restore: error: failed at line 133 (exit 1)
target holds schema    restore: error: the target already has schema(s) from the archive (coverage); restore only into a fresh database
existing name, create  restore: error: database coverage_backup_drill already exists; choose a new name
```

An earlier attempt the same day failed its table comparison because the
Windows PostgreSQL tools end lines with CR LF; the failure path dropped the
drill database as designed (`restore: dropping coverage_backup_drill after the
failure`, and a following query found no such database). The scripts now
strip the CR, and the run above passed.

| Date | Where | Result |
| --- | --- | --- |
| 2026-11-27 | Throwaway PostgreSQL 17.5 cluster, Windows (above) | Passed: 18 of 18 tables, revision 0002, row counts identical; refusal paths as expected |
| — | CI (`restore-drill.sh`) | Not run yet |
| — | Supabase (section 4b) | Not run yet |
