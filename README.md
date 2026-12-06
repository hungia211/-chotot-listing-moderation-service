# Listing Moderation Service

Asynchronous listing moderation service built with FastAPI, PostgreSQL, and a
separate durable Python worker. It supports idempotent submission, automated
R1-R5 decisions, exact duplicate protection, and concurrent-safe human review.

## Prerequisites

Only `make`, Docker with Compose, and `curl` are required. Python is supplied by
the container image.

## Run

```sh
make run
```

The API is available at `http://localhost:8080`. Override the host port with:

```sh
PORT=8081 make run
```

`make run` stays in the foreground. Stopping it removes the project containers
without deleting the persistent PostgreSQL volume.

Health endpoints:

```sh
curl http://localhost:8080/livez
curl http://localhost:8080/readyz
```

Swagger UI is available at `http://localhost:8080/docs`. The normative API is
`openapi.yaml`; the main operations are:

- `POST /v1/listings` with an optional `Idempotency-Key` header;
- `GET /v1/listings` and `GET /v1/listings/{id}`;
- `POST /v1/listings/{id}/decision` for listings in `needs_human`.

New listings always start as `pending`. The worker evaluates them
asynchronously; clients poll the detail endpoint for the result.

## Test

```sh
make test
```

The target builds the application, creates an isolated PostgreSQL database,
applies migrations, loads seeds, runs Pytest, and removes its containers and
volume. No separately running service is required.

## Documentation

- `openapi.yaml`: normative HTTP contract.
- `ASSUMPTIONS.md`: resolved requirement ambiguities.
- `ARCHITECTURE.md`: architecture, concurrency, durability, and probes.
- `AGENTS.md`: project-specific agent configuration and coding invariants.
- `AI-NOTES.md`: concise record of AI-assisted work and confirmation items.

The original JSON files under `seed/` are loaded idempotently at startup.
