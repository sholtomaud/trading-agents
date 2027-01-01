import { test } from 'node:test';
import assert from 'node:assert';
import type { SettingField, SettingGroup } from '../../contract/types.ts';
import { Api } from '../src/services/api.ts';
import { routeBase, settingsPart } from '../src/services/page-context.ts';
import { KIND_GROUPS } from '../src/services/events-view.ts';
import { currentTab } from '../src/services/nav.ts';
import { inputType, parseField, readGroup, savedText, settingsLinks, settingsText, startingValues } from '../src/services/settings-form.ts';

const field = (f: Partial<SettingField>): SettingField => ({
  key: 'hosting_monthly', label: 'Hosting', help: 'h', kind: 'money', value: 0, suggested: 25, min: 0, max: 1e9, step: 1, unit: 'USD a month', options: [], restart: false, ...f,
});
const group = (g: Partial<SettingGroup> = {}): SettingGroup => ({
  key: 'costs', title: 'Costs', help: 'h', applies: 'a', saved_at: null, needs_restart: false,
  fields: [field({}), field({ key: 'tax_provision_rate', label: 'Tax set aside', kind: 'percent', max: 99, suggested: 0 })], ...g,
});

test('a field is parsed by its kind, with a message that says what to enter', () => {
  assert.deepStrictEqual(parseField(field({}), ' 25.5 '), { value: 25.5 });
  assert.deepStrictEqual(parseField(field({}), ''), { error: 'Enter a number.' });
  assert.deepStrictEqual(parseField(field({}), 'abc'), { error: 'Enter a number.' });
  assert.deepStrictEqual(parseField(field({}), '-1'), { error: 'Enter 0 or more.' });
  assert.deepStrictEqual(parseField(field({ kind: 'percent', min: 1, max: 99 }), '100'), { error: 'Enter a number from 1 to 99.' });
  assert.deepStrictEqual(parseField(field({ kind: 'integer', min: 1, max: 50 }), '2.5'), { error: 'Enter a whole number.' });
  assert.deepStrictEqual(parseField(field({ kind: 'boolean' }), true), { value: true });
  assert.deepStrictEqual(parseField(field({ kind: 'time' }), ''), { value: '' });
  assert.deepStrictEqual(parseField(field({ kind: 'time' }), '22:00'), { value: '22:00' });
  assert.deepStrictEqual(parseField(field({ kind: 'text' }), '  '), { error: 'Fill this in.' });
  assert.deepStrictEqual(parseField(field({ kind: 'choice', options: ['low', 'high'] }), 'low'), { value: 'low' });
});

test('a form gives the values to send, or an error per field', () => {
  assert.deepStrictEqual(readGroup(group(), { hosting_monthly: '30', tax_provision_rate: '25' }), {
    ok: true, values: { hosting_monthly: 30, tax_provision_rate: 25 },
  });
  assert.deepStrictEqual(readGroup(group(), { hosting_monthly: '-3', tax_provision_rate: '25' }), {
    ok: false, errors: { hosting_monthly: 'Enter 0 or more.' },
  });
});

test('costs nobody entered start from the suggested amounts, and say nothing is charged yet', () => {
  assert.deepStrictEqual(startingValues(group()), { values: { hosting_monthly: 25, tax_provision_rate: 0 }, suggested: true });
  assert.match(savedText(group()), /Suggested amounts.*Nothing is charged until you save/);
});

test('saved, or already configured, values are shown as they are', () => {
  const saved = group({ saved_at: '2026-12-16T09:30:00Z' });
  assert.deepStrictEqual(startingValues(saved), { values: { hosting_monthly: 0, tax_provision_rate: 0 }, suggested: false });
  assert.strictEqual(savedText(saved), 'Saved 2026-12-16 09:30 UTC.');
  const ini = group({ fields: [field({ value: 80 })] });
  assert.strictEqual(startingValues(ini).suggested, false);
  const risk = group({ key: 'risk', fields: [field({ kind: 'number', value: 3, suggested: 2 })] });
  assert.deepStrictEqual(startingValues(risk).values, { hosting_monthly: 3 });
  assert.strictEqual(savedText(risk), 'Not changed yet: these are the values the app started with.');
});

test('each kind has its input type', () => {
  assert.deepStrictEqual(
    (['money', 'number', 'integer', 'percent', 'boolean', 'choice', 'text', 'time'] as const).map(inputType),
    ['number', 'number', 'number', 'number', 'checkbox', 'select', 'text', 'time']
  );
});

test("the server's [costs] becomes a link to the form, and everything else is escaped", () => {
  assert.strictEqual(
    settingsLinks('None <b> in [costs], so'),
    'None &lt;b&gt; in <a href="/ceo/settings?form=costs">Settings</a>, so'
  );
  assert.strictEqual(settingsText('None in [costs].'), 'None in Settings.');
});

test('the API reads the forms and posts one group', async () => {
  const calls: unknown[] = [];
  const api = new Api('http://h/', async (url, init) => {
    calls.push([init?.method ?? 'GET', url, init?.body]);
    return { ok: true, status: 200, json: async () => ({ groups: [] }) };
  });
  assert.deepStrictEqual(await api.settings(), { state: 'ok', data: { groups: [] } });
  await api.saveSettings('costs', { hosting_monthly: 1 });
  assert.deepStrictEqual(calls, [
    ['GET', 'http://h/api/settings', undefined],
    ['POST', 'http://h/api/settings/costs', '{"values":{"hosting_monthly":1}}'],
  ]);
});

test('the page has its own tab, describes itself, and its event has a filter', () => {
  assert.strictEqual(currentTab('/ceo/settings?form=costs'), '/ceo/settings');
  assert.strictEqual(routeBase('/ceo/settings?form=costs').title, 'Settings');
  const part = settingsPart({ groups: [group({ fields: [field({ value: 80 })] })] });
  assert.deepStrictEqual(part.numbers, [
    { label: 'Costs: Hosting', value_text: '80 USD a month', value: 80, unit: 'USD a month', kind: 'config', glossary: null },
  ]);
  assert.ok(KIND_GROUPS.flatMap((g) => g.kinds).some((k) => k.value === 'settings_changed' && k.label === 'Settings changed'));
});
