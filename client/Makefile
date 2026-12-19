# The web client's containers. Build context is the repository root.
#   make -C client test                      # Apple `container` (default)
#   make -C client test CONTAINER=docker     # Linux and CI
# This sandbox and some networks also need BUILD_FLAGS=--network=host RUN_FLAGS=--network=host.

CONTAINER   ?= container
BUILD_FLAGS ?=
RUN_FLAGS   ?=
ROOT        := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
IMAGE       ?= trading-agents-client

BUILD := $(CONTAINER) build $(BUILD_FLAGS) -f $(ROOT)/client/Containerfile
RUN   := $(CONTAINER) run --rm $(RUN_FLAGS)

.DEFAULT_GOAL := help

.PHONY: help
help: ## List the targets
	@grep -hE '^[a-z][a-z-]*:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

.PHONY: test-image
test-image: ## Build the test stage
	$(BUILD) --target test -t $(IMAGE):test $(ROOT)

.PHONY: test
test: test-image ## Typecheck and unit tests (node --test)
	$(RUN) $(IMAGE):test

.PHONY: build
build: ## Build the production bundle (vite build) inside the image
	$(BUILD) --target build -t $(IMAGE):build $(ROOT)

.PHONY: e2e-image
e2e-image: ## Build the Playwright stage (Python, Node, Chromium)
	$(BUILD) --target e2e -t $(IMAGE):e2e $(ROOT)

.PHONY: e2e
e2e: e2e-image ## Playwright against the real server; report in client/playwright-report
	mkdir -p $(ROOT)/client/playwright-report $(ROOT)/client/test-results
	$(RUN) -v $(ROOT)/client/playwright-report:/repo/client/playwright-report \
	  -v $(ROOT)/client/test-results:/repo/client/test-results $(IMAGE):e2e

.PHONY: e2e-update
e2e-update: e2e-image ## Re-record the screenshot baselines in the same image (then review the PNG diff)
	mkdir -p $(ROOT)/client/test-results
	$(RUN) -v $(ROOT)/client/e2e:/repo/client/e2e \
	  -v $(ROOT)/client/test-results:/repo/client/test-results \
	  $(IMAGE):e2e npx playwright test --update-snapshots

.PHONY: clean
clean: ## Remove the client images and test output
	-$(CONTAINER) image rm $(IMAGE):test $(IMAGE):build $(IMAGE):e2e
	rm -rf $(ROOT)/client/dist $(ROOT)/client/playwright-report $(ROOT)/client/test-results
