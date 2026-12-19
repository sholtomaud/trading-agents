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

.PHONY: e2e-update
e2e-update: ## Re-record the Playwright screenshot baselines in the e2e image
	$(SUB) -C client e2e-update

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

# Running the app on a Mac (work package 7). The runtime image runs detached as $(APP),
# published on 127.0.0.1 only. Settings: server/config.ini, copied from deploy/config.mac.ini
# on the first `make up` and never overwritten. Data (the SQLite store, downloaded market
# data): $(DATA_DIR) on the host, bind-mounted at /app/var.
APP         ?= trading-agents
IMAGE       ?= trading-agents-server
PORT        ?= 8000
DATA_DIR    ?= $(CURDIR)/var
APP_INI     ?= $(CURDIR)/server/config.ini
# The container runs as you, so the files in $(DATA_DIR) are yours.
APP_USER    ?= --user $(shell id -u):$(shell id -g)
AGENT       := com.trading-agents
AGENT_PLIST := $(HOME)/Library/LaunchAgents/$(AGENT).plist

.PHONY: up
up: ## Build and start the app on http://127.0.0.1:8000 (data in var/, settings in server/config.ini)
	@if [ "$(CONTAINER)" = container ]; then $(CONTAINER) system start --enable-kernel-install; fi
	$(SUB) -C server image IMAGE=$(IMAGE)
	@test -f $(APP_INI) || { cp deploy/config.mac.ini $(APP_INI) && echo "Wrote $(APP_INI) from deploy/config.mac.ini"; }
	mkdir -p $(DATA_DIR)
	@$(CONTAINER) stop $(APP) >/dev/null 2>&1 || true
	@$(CONTAINER) rm $(APP) >/dev/null 2>&1 || true
	$(CONTAINER) run -d $(RUN_FLAGS) --name $(APP) $(APP_USER) \
	  -p 127.0.0.1:$(PORT):8000 \
	  -v $(DATA_DIR):/app/var \
	  -v $(APP_INI):/app/server/config.ini:ro \
	  -e TRADING_AGENTS_CONFIG=/app/server/config.ini \
	  $(IMAGE):latest python -m trading_agents --host 0.0.0.0 --port 8000
	@echo "Starting on http://127.0.0.1:$(PORT) (make status, make logs, make down)"

.PHONY: down
down: ## Stop and remove the app's container (the data in var/ is kept)
	-$(CONTAINER) stop $(APP)
	-$(CONTAINER) rm $(APP)

.PHONY: logs
logs: ## Follow the app's logs
	$(CONTAINER) logs -f $(APP)

.PHONY: status
status: ## Show the app's container and ask /api/health
	-@if [ "$(CONTAINER)" = container ]; then $(CONTAINER) ls --all; else $(CONTAINER) ps -a --filter name=$(APP); fi
	@curl -fsS http://127.0.0.1:$(PORT)/api/health && echo || echo "http://127.0.0.1:$(PORT)/api/health is not answering"

.PHONY: install-agent
install-agent: ## macOS: run `make up` at every login (a launchd agent in ~/Library/LaunchAgents)
	mkdir -p $(HOME)/Library/Logs/trading-agents
	python3 tools/launch_agent.py --repo $(CURDIR) --home $(HOME) --out $(AGENT_PLIST)
	-launchctl bootout gui/$$(id -u)/$(AGENT) 2>/dev/null
	launchctl bootstrap gui/$$(id -u) $(AGENT_PLIST)
	@echo "Loaded $(AGENT); its log is ~/Library/Logs/trading-agents/agent.log"

.PHONY: uninstall-agent
uninstall-agent: ## macOS: stop starting the app at login (make down stops the running app)
	-launchctl bootout gui/$$(id -u)/$(AGENT)
	rm -f $(AGENT_PLIST)

.PHONY: clean
clean: ## Remove images, client build output and Python caches
	$(SUB) -C server clean
	$(SUB) -C client clean
	find . \( -path ./.git -o -path ./.venv -o -name node_modules \) -prune \
	  -o -name __pycache__ -type d -prune -exec rm -rf {} +
