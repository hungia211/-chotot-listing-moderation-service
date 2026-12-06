# Architecture

## Overview

The service has three long-running components: a FastAPI HTTP API, a Python
moderation worker, and PostgreSQL. A short-lived initializer runs Alembic
migrations and loads the seed data before the API and worker start. Docker
Compose starts the complete system; `make run` is the only required entry point.

```mermaid
flowchart LR
    Client[Client] -->|HTTP/JSON| API[FastAPI API]
    API -->|transactions and queries| DB[(PostgreSQL)]
    Worker[Moderation Worker] -->|claim jobs and commit results| DB
    Init[Migration and Seed Initializer] --> DB
    API -. no direct RPC .-> Worker
```

The API and worker share application and domain code, but no in-memory state.
PostgreSQL is the single consistency boundary and the only runtime dependency.
The API never performs moderation inline and does not call the worker directly.

## Boundaries and layers

- **API layer:** FastAPI routes, Pydantic request/response models, OpenAPI error
  mapping, and extraction of the optional `Idempotency-Key` header.
- **Application layer:** use cases for submission, reads, automated moderation,
  and human resolution; it owns transaction orchestration.
- **Domain layer:** lifecycle rules, precedence, fingerprints, decisions, and
  reasons. It has no FastAPI or SQLAlchemy dependency. Business decisions and
  ambiguities are documented in `ASSUMPTIONS.md` rather than repeated here.
- **Infrastructure layer:** SQLAlchemy repositories and unit of work,
  PostgreSQL locking and constraints, the job queue, Alembic, seed loading,
  clock, and ID adapters.
- **Worker adapter:** polling, leases, retry scheduling, and invocation of the
  automated-moderation use case. It contains no moderation policy.

These are concrete modules, not a generic repository or event-bus framework.

## Storage

PostgreSQL stores seven tables:

| Table | Responsibility |
| --- | --- |
| `sellers` | Seeded seller identity, trust, and verification data |
| `categories` | Seeded category median prices |
| `banned_keywords` | Seeded prohibited terms |
| `listings` | Listing data, current status, current decision, timestamps, and version |
| `idempotency_keys` | Key-to-listing mapping and canonical request fingerprint |
| `duplicate_claims` | Unique active owner of a structured duplicate fingerprint |
| `moderation_jobs` | Durable queue state, attempts, availability, lease, and errors |

The status and decision are stored together on `listings`. The database enforces
foreign keys, valid states, one job per listing, one listing per idempotency key,
and one owner per duplicate fingerprint. Fingerprints use deterministic typed
serialization; structured values are retained to verify exact equality and fail
safely on a cryptographic hash collision.

All application transactions use PostgreSQL **READ COMMITTED** isolation. The
design relies on explicit row locks, unique constraints, conditional updates,
and short transactions rather than stronger global isolation.

## PostgreSQL-backed job queue

A job is `queued`, `leased`, `retry`, `completed`, or `failed`. A worker polls
with `FOR UPDATE SKIP LOCKED`, claims one eligible row in a short transaction,
increments `attempts`, assigns a random lease token, and commits before running
domain logic. Rule evaluation never holds the polling transaction open.

Defaults are deliberately small and explicit:

- polling interval: 500 ms;
- lease duration: 30 seconds;
- maximum attempts: 5;
- retry backoff: 1, 2, 4, then 8 seconds, capped at 30 seconds;
- batch size: one job per worker poll.

An attempt is counted when a lease is acquired. The fifth attempt may complete
normally. If it fails explicitly, the job becomes `failed`. If its worker dies,
the expired fifth lease is atomically changed to `failed`; it is never reclaimed
for a sixth attempt. Polling handles expired leases before claiming normal work:

1. lock an expired leased job with `FOR UPDATE SKIP LOCKED`;
2. if `attempts >= 5`, mark it `failed` and clear the lease;
3. otherwise reclaim it with a new token and increment the attempt count.

Jobs in `failed` remain queryable for operator investigation. Structured logs
identify the job, listing, attempt count, and last error.

## Transaction boundaries

### Submission

For a new request, one transaction creates the `pending` listing and its queued
moderation job. If an idempotency key is present, the same transaction also
claims the key and stores the request fingerprint. Keyless requests still create
the listing and job atomically.

Expected uniqueness races use `INSERT ... ON CONFLICT DO NOTHING RETURNING`.
They are inspected as domain outcomes rather than caught as an unhandled unique
violation. If a savepoint is needed for another expected constraint conflict,
only that savepoint is rolled back; an aborted PostgreSQL transaction is never
reused.

### Automated moderation

Job claiming and result commitment are separate transactions. The final result
transaction:

1. locks the job and listing;
2. verifies the lease token, attempt, and `pending` listing state;
3. evaluates the transactional duplicate state;
4. acquires an active duplicate claim when required;
5. writes status, decision, reasons, and version;
6. marks the job `completed` and clears its lease.

The duplicate claim, moderation result, and job completion commit together. If
any validity check fails, the entire attempt transaction is rolled back,
including a claim inserted by that attempt.

### Human resolution

A conditional transition from `needs_human` commits the new current decision and
status. Approval retains the existing duplicate claim; rejection deletes the
claim in the same transaction. A concurrent loser observes that the listing is
no longer awaiting review and returns `409`. The listing row is locked before
the transition, and the stored `HUMAN` reason records the moderator identifier
and optional note.

## Concurrency control

### Idempotency

The primary key on `idempotency_keys` selects one concurrent winner. A replay
with the same canonical fingerprint returns the original listing ID and its
current status; a different fingerprint returns `409`. The key is retained for
the lifetime of the listing. A replay creates neither a listing nor another job.

### Duplicate claims

The claim key is derived from the exact structured listing fields defined in
`ASSUMPTIONS.md`. Claim insertion uses `ON CONFLICT DO NOTHING RETURNING` so an
expected race does not abort the surrounding transaction. The current listing
is never treated as its own duplicate.

Under READ COMMITTED, a conflicting claim can be deleted between the failed
insert and the follow-up read. If the conflict row is no longer visible, the
worker retries the insert/read sequence at most three times within the attempt.
If the race remains unresolved, it rolls back and reschedules the job using the
normal retry policy. It never invents a duplicate result from a missing row.

### Lease and stale-worker protection

Lease checks use PostgreSQL `clock_timestamp()`, not transaction-start time or a
worker clock. After locking the job, the completion transaction verifies that
the token still matches and the lease has not expired. Immediately before the
job is changed to `completed`, a guarded update checks
`lease_expires_at > clock_timestamp()` again. A zero-row update invalidates the
attempt and rolls back every listing, decision, and claim change in that
transaction.

The automated phase also requires the listing to remain `pending` at its
expected version. Human resolution requires `needs_human`. These compare-and-set
guards provide at most one committed result per phase even though job execution
is at least once.

## Failure recovery

- A crash before the job-claim commit leaves the job available.
- A crash after claiming but before result commit leaves `pending` data intact;
  the lease later expires.
- A failure inside result commit rolls back the decision, duplicate claim, and
  job completion together.
- A crash after result commit requires no acknowledgement: the job is already
  `completed` in PostgreSQL.
- A stale or expired attempt cannot commit, release another listing's claim, or
  overwrite a human decision.
- Retryable failures clear the lease and set `available_at` using exponential
  backoff. Attempt five transitions to `failed` on failure or lease expiry.

No exactly-once execution is claimed. Correctness comes from at-least-once job
delivery plus guarded, atomic, at-most-once phase commits.

## Startup and shutdown

PostgreSQL starts first. The initializer then applies migrations and idempotently
loads all seed files. Only after successful initialization do the API and worker
start. The API binds to `${PORT:-8080}`. Images and dependencies remain minimal
so a cold `make run` can satisfy the 180-second startup contract.

On shutdown, the API stops accepting new requests, finishes or rolls back open
transactions, and closes its pool. The worker stops polling and may finish its
current attempt within the grace period. If it is terminated, lease expiry makes
the job recoverable. `make run` stays in the foreground and stops only the
resources it started.

## Health probes

- **`/livez`:** returns `200` when the API process can serve requests. It does
  not depend on PostgreSQL or worker health, avoiding dependency-induced restart
  loops.
- **`/readyz`:** returns `200` only when PostgreSQL is reachable, the expected
  migration is applied, all seven tables exist, and required seed tables are
  populated. Otherwise it returns `503`.

Worker heartbeat is not part of API readiness: accepted work remains durable
during a worker restart. Failed jobs and queue delay require separate operational
monitoring in a production deployment.

## Durability and restart behavior

Listings, decisions, keys, claims, and jobs survive API and worker restarts.
They also survive a full Compose restart while the PostgreSQL named volume is
retained. Test cleanup may remove its isolated volume. A database-volume loss is
outside the durability guarantee of this prototype.

After a worker restart, unleased jobs are immediately available and leased jobs
become eligible after their lease expires, except an expired fifth attempt,
which becomes `failed`. API restart does not affect queued work. Seed loading and
migrations are safe to rerun.

## Supported topology

The default Compose topology is one API process, one worker process, and one
PostgreSQL primary. Database constraints and row-level coordination support
multiple API and worker processes against that same primary. Multi-primary,
multi-region, and cross-database operation are not supported.

## Future production improvements

1. Add metrics, tracing, queue-age alerts, failed-job tooling, and audit views.
2. Add authenticated moderator identity and authorization.
3. Run PostgreSQL with managed backups, high availability, and tested restore.
4. Add job and idempotency retention policies after business retention is known.
5. Introduce an outbox and dedicated broker only if external side effects or
   throughput justify the additional consistency boundary.
6. Add lease renewal only if moderation work becomes longer than the current
   bounded local rules.
