# ADR 0004: Verifier runner without network access, one sandbox per job

Status: superseded by ADR 0006 on 2026-11-27. The project no longer runs its
own Linux server, so this design is not built. It is kept because it states
what isolation the PRD originally asked for and what the hosted design gives
up (ADR 0006, "Accepted risk").

Note, 2026-12-08: the statement below that the project does not use Docker was
true when this ADR was written. Docker Compose has since been allowed as an
optional local setup only (ADR 0008); it is not a verifier sandbox.

## Context

PRD section 8 requires every verifier subprocess to run with an argument list,
a 60 second timeout, no network, as a non-root user and in a fresh temporary
directory that is removed afterwards. The worker itself needs the network: it
talks to PostgreSQL (Supabase, ADR 0005). The project does not use Docker, so
isolation comes from systemd on the Linux server.

A first version ran one long-lived runner service. The infra review showed
that every job then shared one UID and one private `/tmp`: code that a crafted
container executes inside a verifier could read or change other users' jobs
running at the same time, or stay behind to tamper with later ones.

## Decision

Each verification request gets its own transient sandbox through systemd
socket activation:

- `coverage-runner.socket` listens on `/run/coverage-runner/runner.sock` with
  `Accept=yes`, `SocketUser=root`, `SocketGroup=coverage-worker`,
  `SocketMode=0660`, so only the worker can connect.
- Every accepted connection starts one instance of `coverage-runner@.service`
  with the connection as its standard input and output
  (`StandardInput=socket`, `StandardOutput=socket`). The instance runs
  `python -m coverage_worker.runner --stdio`, handles exactly one request and
  exits.
- The instance unit sets `DynamicUser=yes` (a fresh UID for this job only),
  `PrivateNetwork=yes`, `PrivateTmp=yes`, `PrivateDevices=yes`,
  `ProtectSystem=strict`, `ProtectHome=yes`, `NoNewPrivileges=yes`,
  `CapabilityBoundingSet=` (empty), `RestrictAddressFamilies=AF_UNIX`,
  `RestrictNamespaces=yes`, `InaccessiblePaths=-/run/dbus -/run/postgresql`,
  `MemoryMax=`, `TasksMax=`, `RuntimeMaxSec=` (adapter timeout plus a
  margin) and `KillMode=control-group`, so every process the verifier started
  dies with the instance, including children that called `setsid`.
- The third-party verifier binaries and the aff4-forensic harness are
  installed read-only under `/opt/coverage/verifiers`.
- Inside the instance, `coverage_core` adapter code runs the verifier in a
  fresh directory under the private `/tmp`, through `coverage_core.process`.
  The instance reports `sandboxed: true` in the outcome it returns; the worker
  records it in the manifest.

Protocol on the connection, one request per connection:

1. Worker sends a 4-byte big-endian length, then a UTF-8 JSON header:
   `{"verifier": "<adapter key>", "profile": {"hash_algorithm": "sha256",
   "signature_form": "cms"}, "mutation_id": "M1"}`.
2. Worker sends a 4-byte big-endian length, then the mutated container bytes
   (at most 25 MiB).
3. The runner instance answers with a 4-byte big-endian length and a UTF-8
   JSON body: the serialized `coverage_core.adapters.AdapterOutcome`.
4. The connection closes and the instance exits. A request that takes longer
   than the adapter timeout plus 10 seconds is abandoned by the worker and
   recorded as Error; `RuntimeMaxSec` stops the instance.

The socket path is configured with `COVERAGE_RUNNER_SOCKET`. When it is not
set (development and the Windows demonstration), the worker runs adapters
in-process and every manifest records `sandboxed: false`.

## Consequences

- The verifier under test cannot reach the database, the api or the internet,
  and cannot see or outlive another job.
- Starting a Python interpreter per job adds start-up time (well under a
  second), small against the 60 second budget.
- Isolation depends on systemd; the unit files are part of `infra/` and are
  checked with `systemd-analyze verify` and `systemd-analyze security`.
- Results produced without the runner are visibly marked as unsandboxed.
