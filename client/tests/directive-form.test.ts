import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Directive } from '../../contract/types.ts';
import {
  DIRECTIVE_TYPES,
  SCOPE_KINDS,
  buildDirective,
  directiveRows,
  fieldsFor,
  scopeText,
  typeLabel,
  type DirectiveForm,
} from '../src/services/directive-form.ts';

const NOW = new Date('2026-12-16T09:30:00Z');
const form = (over: Partial<DirectiveForm> = {}): DirectiveForm => ({
  type: 'note',
  scope_kind: 'fund',
  scope_id: '',
  params: {},
  reason: 'Because I said so',
  expires: '',
  ...over,
});

describe('the form options', () => {
  test('every directive type, each with a label and its parameter fields', () => {
    assert.deepStrictEqual(
      DIRECTIVE_TYPES.map((t) => t.value),
      ['solvency', 'long_hold', 'max_gross_leverage', 'max_drawdown', 'symbol_ban', 'family_ban', 'cost_budget', 'note']
    );
    assert.deepStrictEqual(fieldsFor('solvency').map((f) => f.name), ['reserve_months']);
    assert.deepStrictEqual(fieldsFor('long_hold').map((f) => f.name), ['min_p_gain', 'horizon_days']);
    assert.deepStrictEqual(fieldsFor('max_gross_leverage').map((f) => f.name), ['limit']);
    assert.deepStrictEqual(fieldsFor('max_drawdown').map((f) => f.name), ['limit']);
    assert.deepStrictEqual(fieldsFor('symbol_ban').map((f) => f.name), ['symbols']);
    assert.deepStrictEqual(fieldsFor('family_ban').map((f) => f.name), ['families']);
    assert.deepStrictEqual(fieldsFor('cost_budget').map((f) => f.name), ['monthly_usd']);
    assert.deepStrictEqual(fieldsFor('note').map((f) => f.name), ['text']);
    assert.strictEqual(typeLabel('long_hold'), 'Long hold');
    assert.deepStrictEqual(SCOPE_KINDS.map((s) => s.value), ['fund', 'floor', 'trader', 'strategy', 'room']);
  });

  test('only notes are unenforced', () => {
    assert.deepStrictEqual(DIRECTIVE_TYPES.filter((t) => !t.enforced).map((t) => t.value), ['note']);
  });
});

describe('buildDirective', () => {
  test('a note for the whole fund', () => {
    const r = buildDirective(form({ params: { text: ' Keep it simple ' } }), NOW);
    assert.deepStrictEqual(r, {
      ok: true,
      body: { type: 'note', scope_kind: 'fund', scope_id: null, params: { text: 'Keep it simple' }, reason: 'Because I said so', expires_at: null },
    });
  });

  test('the reason is required', () => {
    const r = buildDirective(form({ reason: '   ', params: { text: 'x' } }), NOW);
    assert.strictEqual(r.ok, false);
    assert.deepStrictEqual(!r.ok && r.errors, { reason: 'Give the reason in your own words.' });
  });

  test('solvency: reserve months, a positive number', () => {
    assert.deepStrictEqual(buildDirective(form({ type: 'solvency', params: { reserve_months: '6' } }), NOW), {
      ok: true,
      body: { type: 'solvency', scope_kind: 'fund', scope_id: null, params: { reserve_months: 6 }, reason: 'Because I said so', expires_at: null },
    });
    for (const bad of ['', 'abc', '0', '-1']) {
      const r = buildDirective(form({ type: 'solvency', params: { reserve_months: bad } }), NOW);
      assert.strictEqual(r.ok, false, bad);
      assert.ok(!r.ok && r.errors.reserve_months, bad);
    }
  });

  test('long hold: probability between 0 and 1, whole days; one strategy is chosen by the scope', () => {
    const ok = buildDirective(form({ type: 'long_hold', params: { min_p_gain: '0.6', horizon_days: '1825' } }), NOW);
    assert.deepStrictEqual(ok.ok && ok.body.params, { min_p_gain: 0.6, horizon_days: 1825 });
    const one = buildDirective(form({ type: 'long_hold', scope_kind: 'strategy', scope_id: ' trend_1d ', params: { min_p_gain: '0.6', horizon_days: '30' } }), NOW);
    assert.deepStrictEqual(one.ok && [one.body.scope_kind, one.body.scope_id, one.body.params], ['strategy', 'trend_1d', { min_p_gain: 0.6, horizon_days: 30 }]);
    const bad = buildDirective(form({ type: 'long_hold', params: { min_p_gain: '1.5', horizon_days: '2.5' } }), NOW);
    assert.strictEqual(bad.ok, false);
    assert.deepStrictEqual(Object.keys(!bad.ok ? bad.errors : {}).sort(), ['horizon_days', 'min_p_gain']);
  });

  test('leverage is positive; drawdown is a fraction below 1', () => {
    const lev = buildDirective(form({ type: 'max_gross_leverage', params: { limit: '1.5' } }), NOW);
    assert.deepStrictEqual(lev.ok && lev.body.params, { limit: 1.5 });
    assert.strictEqual(buildDirective(form({ type: 'max_gross_leverage', params: { limit: '0' } }), NOW).ok, false);
    const dd = buildDirective(form({ type: 'max_drawdown', params: { limit: '0.2' } }), NOW);
    assert.deepStrictEqual(dd.ok && dd.body.params, { limit: 0.2 });
    assert.strictEqual(buildDirective(form({ type: 'max_drawdown', params: { limit: '20' } }), NOW).ok, false);
  });

  test('symbol and family bans take a list, cleaned and de-duplicated', () => {
    const s = buildDirective(form({ type: 'symbol_ban', params: { symbols: 'btcusdt, ETHUSDT  btcusdt' } }), NOW);
    assert.deepStrictEqual(s.ok && s.body.params, { symbols: ['BTCUSDT', 'ETHUSDT'] });
    assert.strictEqual(buildDirective(form({ type: 'symbol_ban', params: { symbols: ' , ' } }), NOW).ok, false);
    assert.strictEqual(buildDirective(form({ type: 'symbol_ban', params: { symbols: 'BTC/USDT' } }), NOW).ok, false);
    const f = buildDirective(form({ type: 'family_ban', params: { families: 'Velez_Gate,carry' } }), NOW);
    assert.deepStrictEqual(f.ok && f.body.params, { families: ['velez_gate', 'carry'] });
    assert.strictEqual(buildDirective(form({ type: 'family_ban', params: { families: '' } }), NOW).ok, false);
  });

  test('cost budget: dollars a month, zero allowed', () => {
    const c = buildDirective(form({ type: 'cost_budget', params: { monthly_usd: '250' } }), NOW);
    assert.deepStrictEqual(c.ok && c.body.params, { monthly_usd: 250 });
    assert.strictEqual(buildDirective(form({ type: 'cost_budget', params: { monthly_usd: '0' } }), NOW).ok, true);
    assert.strictEqual(buildDirective(form({ type: 'cost_budget', params: { monthly_usd: '-5' } }), NOW).ok, false);
  });

  test('a note needs its text', () => {
    const r = buildDirective(form({ params: { text: '' } }), NOW);
    assert.ok(!r.ok && r.errors.text);
  });

  test('a scope other than the fund needs an id', () => {
    const r = buildDirective(form({ scope_kind: 'floor', scope_id: ' ', params: { text: 'x' } }), NOW);
    assert.ok(!r.ok && r.errors.scope_id);
    const ok = buildDirective(form({ scope_kind: 'floor', scope_id: 'directional', params: { text: 'x' } }), NOW);
    assert.deepStrictEqual(ok.ok && [ok.body.scope_kind, ok.body.scope_id], ['floor', 'directional']);
  });

  test('an expiry is a date after today, sent as midnight UTC', () => {
    const ok = buildDirective(form({ expires: '2027-01-31', params: { text: 'x' } }), NOW);
    assert.strictEqual(ok.ok && ok.body.expires_at, '2027-01-31T00:00:00Z');
    for (const bad of ['2026-12-16', '2026-01-01', 'soon', '2027-02-30']) {
      const r = buildDirective(form({ expires: bad, params: { text: 'x' } }), NOW);
      assert.ok(!r.ok && r.errors.expires, bad);
    }
  });

  test('an unknown type is refused', () => {
    const r = buildDirective(form({ type: 'bogus' }), NOW);
    assert.ok(!r.ok && r.errors.type);
  });
});

describe('directiveRows', () => {
  const d = (over: Partial<Directive>): Directive => ({
    type: 'note',
    scope_kind: 'fund',
    scope_id: null,
    params: {},
    reason: 'r',
    expires_at: null,
    id: 1,
    issued_at: '2026-12-16T00:00:00Z',
    revoked_at: null,
    active: true,
    enforced: false,
    summary: 's',
    ...over,
  });

  test('active first, then revoked, each newest first', () => {
    const rows = directiveRows([
      d({ id: 1, issued_at: '2026-12-10T00:00:00Z' }),
      d({ id: 2, issued_at: '2026-12-12T00:00:00Z', active: false, revoked_at: '2026-12-13T00:00:00Z' }),
      d({ id: 3, issued_at: '2026-12-14T00:00:00Z' }),
      d({ id: 4, issued_at: '2026-12-15T00:00:00Z', active: false, revoked_at: '2026-12-15T05:00:00Z' }),
    ]);
    assert.deepStrictEqual(rows.map((r) => r.id), [3, 1, 4, 2]);
  });

  test('a row in words', () => {
    const [r] = directiveRows([
      d({ id: 5, type: 'solvency', enforced: true, scope_kind: 'floor', scope_id: 'directional', expires_at: '2027-01-31T00:00:00Z', issued_at: '2026-12-16T09:00:00Z' }),
    ]);
    assert.deepStrictEqual(r, {
      id: 5,
      type: 'Solvency',
      scope: 'Floor: directional',
      summary: 's',
      reason: 'r',
      issued: '2026-12-16 09:00 UTC',
      expires: '2027-01-31',
      enforcement: 'Enforced',
      active: true,
      state: 'Active',
    });
    const [n] = directiveRows([d({ revoked_at: '2026-12-17T00:00:00Z', active: false })]);
    assert.strictEqual(n.enforcement, 'Note (not enforced)');
    assert.strictEqual(n.expires, 'no expiry');
    assert.strictEqual(n.state, 'Revoked 2026-12-17');
    const [expired] = directiveRows([d({ active: false, expires_at: '2026-12-15T00:00:00Z' })]);
    assert.strictEqual(expired.state, 'Expired 2026-12-15');
  });

  test('scopeText', () => {
    assert.strictEqual(scopeText('fund', null), 'The whole fund');
    assert.strictEqual(scopeText('strategy', 'trend_1d'), 'Strategy: trend_1d');
  });
});
