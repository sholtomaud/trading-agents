# CLAUDE.md

[AGENTS.md](AGENTS.md) is the standard for this repository; read it first. This file does not
restate it, so the two cannot drift apart. Add new rules to AGENTS.md.

Claude Code specifics:

- Work test first (AGENTS.md, "Test-driven development"): write the test, watch it fail, then code.
- Run `make test-fast CONTAINER=docker` while working and `make test CONTAINER=docker` before saying a
  task is done; report failures as they are. Behind a proxy add
  `BUILD_FLAGS=--network=host RUN_FLAGS=--network=host`.
- Keep the `Co-Authored-By:` trailer Claude Code adds to commits.
