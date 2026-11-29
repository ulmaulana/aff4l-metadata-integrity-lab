# ADR 0007: Local accounts with a username and password

Status: accepted by the project owner, 2026-11-29 (changes PRD F1; amends the
secrets list of ADR 0005)

## Context

PRD F1 had users sign in with GitHub or Google (OAuth 2.0 and OpenID
Connect), with no password stored. That needs an OAuth application per
environment (production, the Windows presentation, every developer machine),
client secrets in each, and a provider account for every examiner and
student who wants to try the lab. Admins were named by provider subject in
`COVERAGE_ADMIN_SUBJECTS`.

The lab cannot send email, so an email address could never be verified or
used to reset a password.

## Decision

1. **Local accounts.** Users register and sign in with a username and a
   password stored in PostgreSQL. GitHub and Google sign-in, Authlib, the
   `oauth_state` table and the OAuth settings are removed. No email address
   is collected; the stored personal data is the username and the display
   name.
2. **Usernames.** 3 to 32 characters from `a-z 0-9 _ -`, starting with a
   letter or digit, compared case-insensitively and stored lower-case.
   `admin`, `administrator`, `root`, `system`, `demo`, `support`, `api`,
   `coverage`, `examiner` and every name starting with `github-` or
   `google-` cannot be registered.
3. **Passwords.** Normalized with NFKC, then 10 to 128 characters, not equal
   to the username; no composition rules. They are hashed with Argon2id from
   `cryptography` (19,456 KiB, 2 iterations, 1 lane, 16-byte salt, 32-byte
   output: OWASP's minimum profile, about 40 ms, which fits a Vercel
   function) and stored as the PHC string. A successful sign-in rehashes a
   hash made with other parameters. Passwords are never logged, stored in
   plain text, written to the audit log or returned in a response,
   validation errors included.
4. **Sign-in.** An unknown username, a wrong password, the system account,
   an account awaiting deletion and an account without a password all get the
   same 401 `invalid_credentials` after the same Argon2id work. Failed
   attempts are throttled per username and per client address (IPv6 by its
   /64) with a temporary 429 and `Retry-After`; no account is ever locked
   permanently. Registration is limited per client address. The counters use
   the existing `rate_limit_window` table, keyed by HMACs. A sign-in locks the
   account row and checks the hash again before it creates the session, so a
   password change, reset, deletion or sign-out everywhere that happens during
   the check always wins. An account keeps at most its 10 newest sessions.
5. **CSRF without a session.** Registration and sign-in pass the Origin check
   and a double-submit check: `GET /api/me` gives a signed-out browser the
   `coverage_csrf` cookie, and the form sends it back in `X-CSRF-Token`. Both
   issue a new session and end the one the browser presented.
6. **Admins and resets from the command line.** `is_admin` on the account is
   set only with `python -m coverage_api.manage set-admin <username>`. A
   forgotten password is reset by the operator with
   `manage reset-password <username>`, which asks for the password twice or,
   with `--generate`, prints a random one once, and ends every session of the
   account. Neither command accepts a password as an argument.
7. **Existing accounts.** Migration 0004 keeps the system account (username
   `demo`), renames every other account `github-<subject>` or
   `google-<subject>` without a password, drops the admin role and ends every
   session. Such an account can sign in again once the operator resets its
   password. The migration cannot be downgraded.
8. **Erasure ledger.** Entries are named by the HMAC of the immutable account
   identity `user:<id>:<created_at>` instead of `provider:subject`.

## Consequences

- Open registration on a public site: anyone can create accounts. The
  registration limit per address and the per-account quotas (storage, runs per
  day, queued jobs; PRD section 9) bound what one visitor can do, and admins
  can suspend or delete accounts. Visitors behind one shared address (a campus
  network) share its registration limit.
- The per-username failure limit lets anyone who knows a username block its
  sign-in for up to 15 minutes at a time with ten wrong passwords; it never
  locks the account for longer, and whether to keep it is the owner's
  separate decision.
- No self-service reset: a user who forgets the password asks the operator,
  who runs `manage reset-password`. There is no recovery path the lab cannot
  carry out itself.
- The first admin is created by registering in the browser and then running
  `manage set-admin <username>` against the database. An environment list of
  usernames would let whoever registered that name first become admin, so
  there is none.
- No OAuth applications, client secrets or callback URLs to set up for
  production, the Windows presentation or development; sign-in works offline.
- The lab now holds password hashes, so a database dump is more sensitive:
  backups stay encrypted (`docs/operations/backup-and-restore.md`).
- Accounts migrated from OAuth cannot sign in until the operator resets them.
