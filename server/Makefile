# The agent server's containers. Build context is the repository root.
#   make -C server test                      # Apple `container` (default)
#   make -C server test CONTAINER=docker     # Linux and CI
# This sandbox and some networks also need BUILD_FLAGS=--network=host RUN_FLAGS=--network=host.

CONTAINER   ?= container
BUILD_FLAGS ?=
RUN_FLAGS   ?=
ROOT        := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
IMAGE       ?= trading-agents-server
PORT        ?= 8000
# Last complete UTC day for `make fixtures`.
CUTOFF      ?=
# Files written back to the host belong to you, not root.
HOST_USER   ?= --user $(shell id -u):$(shell id -g)

BUILD := $(CONTAINER) build $(BUILD_FLAGS) -f $(ROOT)/server/Containerfile
RUN   := $(CONTAINER) run --rm $(RUN_FLAGS)

.DEFAULT_GOAL := help

.PHONY: help
help: ## List the targets
	@grep -hE '^[a-z][a-z-]*:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

.PHONY: test-image
test-image: ## Build the test stage
	$(BUILD) --target test -t $(IMAGE):test $(ROOT)

.PHONY: test
test: test-image ## Every Python test (golden, vendored, server) and the contract check
	$(RUN) $(IMAGE):test

.PHONY: test-unit
test-unit: test-image ## Server unit tests only (fast; used by the pre-commit hook)
	$(RUN) -w /repo/server $(IMAGE):test python -m unittest discover -s tests -t .

.PHONY: image
image: ## Build the runtime image (server + built client)
	$(BUILD) --target runtime -t $(IMAGE):latest $(ROOT)

.PHONY: smoke
smoke: image ## Start the runtime image on PORT and fetch /api/trials and /
	@cid=$$($(CONTAINER) run -d --rm $(RUN_FLAGS) -p $(PORT):8000 $(IMAGE):latest \
	  python -m trading_agents --host 0.0.0.0 --port $(PORT)); \
	trap '$(CONTAINER) stop $$cid >/dev/null' EXIT; \
	for i in $$(seq 1 30); do curl -fsS http://127.0.0.1:$(PORT)/api/trials >/dev/null 2>&1 && break; sleep 1; done; \
	curl -fsS http://127.0.0.1:$(PORT)/api/trials | head -c 300; echo; \
	curl -fsS http://127.0.0.1:$(PORT)/ | grep -qi '<!doctype html' && echo 'GET / serves the client'

.PHONY: contract
contract: test-image ## Regenerate contract/ (OpenAPI, AsyncAPI, TypeScript types) on the host
	$(RUN) $(HOST_USER) -v $(ROOT)/contract:/repo/contract $(IMAGE):test python tools/contract.py

.PHONY: fixtures
fixtures: test-image ## Re-record fixtures to CUTOFF=YYYY-MM-DD and rebuild golden files (network)
	test -n "$(CUTOFF)" || { echo 'Set CUTOFF=YYYY-MM-DD (the last complete UTC day)'; exit 1; }
	$(RUN) $(HOST_USER) -v $(ROOT)/fixtures:/repo/fixtures $(IMAGE):test \
	  sh -ec 'python -I tools/fixtures.py record --cutoff $(CUTOFF); python -I tools/fixtures.py golden; python -m unittest discover -s tests'

.PHONY: clean
clean: ## Remove the server images
	-$(CONTAINER) image rm $(IMAGE):test $(IMAGE):latest
