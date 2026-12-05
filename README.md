# Listing Moderation Service

Asynchronous listing moderation service built with FastAPI, PostgreSQL, and a
separate Python worker. The current Sprint 3 implementation provides the
database schema, migrations, seed loading, process startup, and health probes.
Listing and moderation use cases are intentionally not implemented yet.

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

The original JSON files under `seed/` are loaded idempotently at startup.
