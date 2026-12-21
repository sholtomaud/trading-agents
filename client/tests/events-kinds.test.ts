import { test } from 'node:test';
import assert from 'node:assert';
import { EVENT_KINDS, KIND_GROUPS } from '../src/services/events-view.ts';

test('the kind filter covers every kind the server logs, grouped by who decided it', () => {
  assert.deepStrictEqual(
    KIND_GROUPS.map((g) => g.label),
    ['Fund and floors', 'CEO: alerts, directives and risk', 'Seed trials']
  );
  const all = KIND_GROUPS.flatMap((g) => g.kinds.map((k) => k.value));
  assert.strictEqual(new Set(all).size, all.length);
  for (const k of EVENT_KINDS) assert.ok(all.includes(k), k);
  for (const k of ['strategy_joined', 'strategy_ranked', 'strategy_probation', 'strategy_retired', 'rebalanced',
    'capital_split', 'gate_tuned', 'alert_raised', 'alert_cleared', 'directive_breach', 'directive_cleared',
    'risk_breach', 'risk_cleared']) {
    assert.ok(all.includes(k as never), k);
  }
  const fund = KIND_GROUPS[0].kinds;
  assert.deepStrictEqual(fund.find((k) => k.value === 'gate_tuned'), { value: 'gate_tuned', label: 'Gate tuned' });
});
