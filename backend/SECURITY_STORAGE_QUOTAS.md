# Durable document storage limits

This change extends the security fixes already in `48a31a8`; it does not deploy
the application or run a new scanner. PostgreSQL is required for storage writes.

## Intake and ownership

An IMAP `From` or `Authentication-Results` header never grants a client identity.
New mail remains unassigned and its jobs blocked for the existing authorized
operator workflow, even when the legacy auto-assignment flag is enabled.
Authenticated order/draft uploads use the server-authorized resource client.

Only deterministic MIME/attachment validation failures are rejected permanently.
The rejection audit and UID checkpoint commit together. Each completed UID is
committed independently; quota, disk, transport, DB and unexpected programming
errors stop the mailbox without advancing that UID. A dedicated PostgreSQL
session advisory lock serializes the mailbox across business commits.
UIDVALIDITY changes and legacy cursors without provenance require operator review.

## Capacity accounting

Migration `0200_document_storage_budget.sql` creates the durable ledger and
technical event history, adds UIDVALIDITY, and widens `last_uid` to BIGINT.
Reservations commit independently **before** filesystem writes. They include
RAW mail, TEMP originals, the first CLEAN/QUARANTINE copy, additional publication
copies, job admission and persistent normalized image PDFs. Image PDF encoding is
bounded in memory before its exclusive file write. A fresh extraction attempt
uses a fresh, charged target; existing exact publication bytes can be reused.

Global, mailbox, sender and client byte/job limits are checked atomically.
Sender buckets are abuse accounting for untrusted addresses, not authentication;
the mailbox/global limits still apply when addresses rotate. Unassigned mail uses
a separate conservative client bucket. Reservations cover retained duplicates,
failed/blocked work and possible orphan files. A business rollback or worker
restart never refunds an uncertain write or makes a job credit reusable.

Defaults are configured by `STORAGE_QUOTA_*`: global 1 GiB/10,000 jobs, mailbox
256 MiB/2,000, sender 64 MiB/500, client 256 MiB/2,000, plus 256 MiB free-space
reserve. A RAW intake also consumes a durable job unit. These are conservative
capacity ceilings, not a claim that external writers share this ledger.

## Rollout and rollback

Apply the migration through the existing migration runner before enabling new
writers. An empty storage root can be registered atomically. A nonempty root
without an existing ledger fails closed: stop intake and prepare a verified
inventory/baseline reconciliation first. Never register existing bytes as zero.
This PR does not perform that operational reconciliation or change a deployment.

Automatic deletion, garbage collection and quota refunds are not implemented or
enabled. Capacity reclamation requires verified retention/archive-before-delete
and explicit reconciliation. Do not truncate the ledger to resume ingestion.

The rollback script is idempotent on an unused ledger and refuses to drop a used
ledger. It preserves UID/cursor provenance. For a used installation, stop intake,
preserve the ledger/files/audit, and reconcile before any separately reviewed
rollback; reverting to an unbounded old writer is not a safe capacity rollback.

## Regression evidence

`test_daybreak_imap_security.py` uses dedicated PostgreSQL schemas and real files
for multi-process limits, restart/rollback, quota deferral, durable per-UID progress,
sender isolation, publication and artifact bounds. `test_daybreak_session_security.py`
uses real login/session cookies, the full ASGI application, and PostgreSQL for
tenant denials, password/audit atomicity and authorized agent claim/result.
`test_daybreak_linux_policy.py` separately exercises the real POSIX policy reader
against new synthetic root-owned public files; it requires an isolated Linux root
test invocation. It does not read or alter a deployment designation.

The PG fixture deliberately accepts only the dedicated local `daybreak_security_test`
cluster/socket identified in the fixture. Do not point these tests at a runtime DB.
There is no production DB migration, live mailbox polling, external submission,
production policy modification, or paid security scan in these checks.
