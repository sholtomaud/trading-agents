# Trading Agents: every build and test runs in a container.
#   make test                                 # Apple `container` (default, macOS)
#   make test CONTAINER=docker                # Linux and CI
# Pass BUILD_FLAGS / RUN_FLAGS through to every build / run (for example
# BUILD_FLAGS=--network=host RUN_FLAGS=--network=host behind a proxy).
#
# Each target declares its own .PHONY line, so a new target never edits a shared line.

CONTAINER   ?= container
BUILD_FLAGS ?=
RUN_FLAGS   ?=
export CONTAINER BUILD_FLAGS RUN_FLAGS

SUB := $(MAKE) --no-print-directory

.DEFAULT_GOAL := help

.PHONY: help
help: ## List the targets
	@grep -hE '^[a-z][a-z-]*:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'
	@echo "  (server/ and client/ have their own Makefiles: make -C server help)"

.PHONY: test
test: ## Everything: server and research tests, contract check, client tests, Playwright
	$(SUB) -C server test
	$(SUB) -C client test
	$(SUB) -C client e2e

.PHONY: test-fast
test-fast: ## Server and client unit tests only (the pre-commit hook)
	$(SUB) -C server test-unit
	$(SUB) -C client test

.PHONY: contract
contract: ## Regenerate contract/ from the server's models (writes to the host)
	$(SUB) -C server contract

.PHONY: fixtures
fixtures: ## Re-record market fixtures and golden outputs: make fixtures CUTOFF=YYYY-MM-DD (network)
	$(SUB) -C server fixtures

.PHONY: images
images: ## Build every image (server runtime, test stages, Playwright)
	$(SUB) -C server image test-image
	$(SUB) -C client test-image e2e-image

.PHONY: hooks
hooks: ## Turn on the tracked git hooks in .githooks/ (needs only git)
	git config core.hooksPath .githooks

.PHONY: up
up: ## Run the app (work package 7)
	@echo "make up is not built yet: work package 7 (Mac deployment). For now: make -C server smoke"

.PHONY: down
down: ## Stop the app (work package 7)
	@echo "make down is not built yet: work package 7 (Mac deployment)."

.PHONY: clean
clean: ## Remove images, client build output and Python caches
	$(SUB) -C server clean
	$(SUB) -C client clean
	find . \( -path ./.git -o -path ./.venv -o -name node_modules \) -prune \
	  -o -name __pycache__ -type d -prune -exec rm -rf {} +
