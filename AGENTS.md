# Listing Moderation Service Agent Guide

## Project context

This repository implements the asynchronous Listing Moderation Service defined
by `openapi.yaml`. Read `ASSUMPTIONS.md` and `ARCHITECTURE.md` before changing
behavior. The OpenAPI paths, payloads, and status codes are normative; do not
change them or the files under `seed/` without explicit user direction.

## Architecture

- Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, and psycopg 3.
- PostgreSQL is both the source of truth and the durable job queue.
- API, application, domain, infrastructure, and worker boundaries must remain
  explicit. Domain code must not import FastAPI or SQLAlchemy.
- API handlers validate/translate only; application services own transactions.
- Use READ COMMITTED transactions, database constraints, guarded updates, and
  short row locks. Do not hide commits inside repositories.

## Business invariants

- New submissions are persisted as `pending`; moderation is never inline.
- A listing and its moderation job are created atomically, even without an
  idempotency key. With a key, its claim is part of the same transaction.
- Rule precedence is R1, R3, R5, R4, R2, then default approval. R1 and R3 apply
  to every seller; R1 wins when R1 and R3 both trigger.
- R4 requires a verified seller and bypasses only R2.
- One moderation result may commit per phase. Stale workers must roll back all
  listing, decision, claim, and job changes.
- One structured duplicate fingerprint may have only one active owner. A
  listing is never its own duplicate.
- A fifth failed or expired attempt becomes `failed`; there is no sixth claim.
- Lease validity uses PostgreSQL `clock_timestamp()`.
- Human decisions transition only from `needs_human`; approval retains the
  duplicate claim, rejection releases it, and concurrent decisions have one winner.

## Coding conventions

- Use type annotations and small, explicit functions.
- Store timestamps as timezone-aware UTC values.
- Prefer deterministic pure domain logic and dependency injection at process
  boundaries.
- Expected uniqueness races use PostgreSQL `ON CONFLICT` or a savepoint; never
  continue using an aborted transaction.
- Add integration tests for transaction or locking behavior; do not substitute
  SQLite for PostgreSQL semantics.
- Keep dependencies pinned and avoid infrastructure not required by the brief.

## Commands

- `make run`: build and run the complete service in the foreground.
- `make test`: create an isolated test database, run tests, and clean it up.

