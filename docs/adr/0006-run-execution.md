# ADR 0006: Run execution without a resident worker

Status: accepted, 2026-11-27 (supersedes ADR 0004)

## Context

With the api as a Vercel function (ADR 0005) there is no long-lived worker
process and no host to isolate verifiers on. The PRD still requires that
automated runs are queued, that the page updates as each finishes (F7), that
at most 5 runs execute at once, and that runs survive restarts.

In practice automated runs are short: the reference verifier needs
milliseconds to about a second even for a 25 MB container. factum-rs and
Gemino are manual and never run on the service. The aff4-forensic harness is
a Linux binary that, from its source, cannot open AFF4-L logical containers.

## Decision

1. **Queue in PostgreSQL, processed in batches.** Procrastinate stays the
   queue, in the `coverage` schema, without LISTEN/NOTIFY. The api processes
   queued jobs in a batch that stops when the queue is empty or a time budget
   is used up (well inside the function's maximum duration), with
   Procrastinate's worker in its non-waiting mode.
2. **Two triggers, one code path.** `pg_cron` in Supabase calls
   `POST /api/internal/process` every minute with a secret header (stored in
   Supabase Vault, sent with `pg_net`). While a run set page is open, the
   page calls `POST /api/run-sets/{id}/process` for that user's own queued
   runs, so results appear without waiting for the next minute. Both call the
   same batch function.
3. **At most 5 runs at once.** A batch claims a run only while fewer than 5
   runs are executing across the whole service; the claim and the check
   happen in one transaction.
4. **Restarts.** A run left executing by a batch that was cut off is retried
   once by a later batch and otherwise recorded as Error with the reason.
5. **What runs in the service.** Only the reference verifier and the OpenSSL
   command line. The aff4-forensic adapter reports itself unavailable in the
   service; its runs are made with `coverage-lab run --verifier aff4-forensic
   --format json` on Linux (CI builds the harness) and imported into the run
   set. The import accepts a manifest only when its recipe digest, source
   digest and mutated container digest match the run set's own mutation and
   its verifier and version match a known adapter; imported runs are marked
   as imported everywhere, like manual runs.
6. **Windows presentation and development.** A local loop calls the same
   batch function; no worker process exists anywhere.

## Accepted risk

ADR 0004 asked for verifiers without network access, as a separate
unprivileged user, one sandbox per job. A Vercel function offers none of
these. A crafted container that exploited the OpenSSL command line could
reach the network and could read the function's own environment, which holds
the database URL and the Storage key. Mitigations:

- verifier subprocesses get a minimal environment without secrets, an
  argument list, a 60 second timeout and a fresh temporary directory;
- every input is bounded first (25 MB container, 2,000 members, 1 MiB Turtle
  stores, 64 KiB signatures) and parsed in memory;
- only OpenSSL runs as a separate binary in the service; third-party
  verifiers do not;
- the database role used by the function owns only the `coverage` schema,
  and the Storage key is limited to the one bucket where the plan allows it;
- manifests record `sandboxed: false`, so no result claims an isolation it
  did not have.

## Consequences

- No worker app: the queue code moves into `apps/api` and `apps/worker` is
  removed from the monorepo.
- Results can lag by up to a minute when no page is open.
- The aff4-forensic column is filled by imports, not by the service.
- Moving back to a host with real isolation means reviving ADR 0004.
