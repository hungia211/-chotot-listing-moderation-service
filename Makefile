.PHONY: run test

PORT ?= 8080
COMPOSE ?= docker compose
RUN_PROJECT ?= listing-moderation
TEST_PROJECT ?= listing-moderation-test

## run: build and run the complete service in the foreground.
run:
	@set -eu; \
	trap '$(COMPOSE) -p $(RUN_PROJECT) down --remove-orphans' EXIT INT TERM; \
	PORT=$(PORT) $(COMPOSE) -p $(RUN_PROJECT) up --build --remove-orphans

## test: run tests with an isolated PostgreSQL database and always clean up.
test:
	@set -eu; \
	trap '$(COMPOSE) -p $(TEST_PROJECT) -f compose.test.yaml down -v --remove-orphans' EXIT INT TERM; \
	$(COMPOSE) -p $(TEST_PROJECT) -f compose.test.yaml up --build \
		--abort-on-container-exit --exit-code-from test

