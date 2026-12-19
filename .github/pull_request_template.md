## Summary

<!-- What changed and why. -->

Fixes #

## Verification

Paste the commands you ran and their summary lines.

- [ ] Tests written first and seen to fail for the expected reason (TDD, see AGENTS.md)
- [ ] `make test-fast CONTAINER=docker` (or Apple `container`) passes
- [ ] `make test CONTAINER=docker` passes: golden, vendored, server, contract check, client unit, Playwright
- [ ] `make contract` gives no diff (when models or the API changed)
- [ ] No existing test modified, skipped or disabled (or a maintainer applied `allow-test-change`)

## Performance claims

- [ ] This PR makes no claim about returns, Sharpe or edge, **or** the claim comes from the vendored
      engines on recorded real market data, net of costs, on a held-out window, with N trials and a
      buy-and-hold baseline stated (see AGENTS.md, "Backtest and performance integrity")
