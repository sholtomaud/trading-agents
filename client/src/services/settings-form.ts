/**
 * The settings forms (GET /api/settings): what each field's input is, parsing what was typed, the
 * values a form starts from, and links to the forms in the server's own words.
 */
import type { SettingField, SettingGroup } from '../../../contract/types.ts';
import { escapeHtml } from './format.ts';

export type SettingValue = SettingField['value'];
/** What an input holds: a checkbox's state, or any other input's text. */
export type Raw = string | boolean;

const INPUTS: Record<SettingField['kind'], 'number' | 'checkbox' | 'select' | 'text' | 'time'> = {
  money: 'number',
  number: 'number',
  integer: 'number',
  percent: 'number',
  boolean: 'checkbox',
  choice: 'select',
  text: 'text',
  time: 'time',
};
export const inputType = (kind: SettingField['kind']) => INPUTS[kind];

function rangeText(f: SettingField): string {
  if (f.kind === 'money' && f.min === 0) return 'Enter 0 or more.';
  return `Enter a number from ${f.min} to ${f.max}.`;
}

/** The value to send, or what to enter instead. The server checks again. */
export function parseField(f: SettingField, raw: Raw): { value: SettingValue } | { error: string } {
  if (f.kind === 'boolean') return { value: raw === true };
  const s = String(raw).trim();
  if (inputType(f.kind) === 'number') {
    const n = Number(s);
    if (s === '' || !Number.isFinite(n)) return { error: 'Enter a number.' };
    if ((f.min !== null && n < f.min) || (f.max !== null && n > f.max)) return { error: rangeText(f) };
    if (f.kind === 'integer' && !Number.isInteger(n)) return { error: 'Enter a whole number.' };
    return { value: n };
  }
  if (s === '' && f.kind !== 'time') return { error: 'Fill this in.' };
  return { value: s };
}

export type ReadGroup = { ok: true; values: Record<string, SettingValue> } | { ok: false; errors: Record<string, string> };

export function readGroup(g: SettingGroup, raw: Record<string, Raw>): ReadGroup {
  const values: Record<string, SettingValue> = {};
  const errors: Record<string, string> = {};
  for (const f of g.fields) {
    const r = parseField(f, raw[f.key] ?? '');
    if ('error' in r) errors[f.key] = r.error;
    else values[f.key] = r.value;
  }
  return Object.keys(errors).length ? { ok: false, errors } : { ok: true, values };
}

/** Costs nobody has entered, here or in the .ini. */
const untouchedCosts = (g: SettingGroup) =>
  g.key === 'costs' && g.saved_at === null && g.fields.every((f) => f.kind !== 'money' || f.value === 0);

export const suggestedValues = (g: SettingGroup): Record<string, SettingValue> => Object.fromEntries(g.fields.map((f) => [f.key, f.suggested]));

/** What the form shows first: the values in force, or the suggested amounts for costs nobody entered. */
export function startingValues(g: SettingGroup): { values: Record<string, SettingValue>; suggested: boolean } {
  return untouchedCosts(g)
    ? { values: suggestedValues(g), suggested: true }
    : { values: Object.fromEntries(g.fields.map((f) => [f.key, f.value])), suggested: false };
}

export function savedText(g: SettingGroup): string {
  if (g.saved_at) return `Saved ${g.saved_at.slice(0, 10)} ${g.saved_at.slice(11, 16)} UTC.`;
  if (untouchedCosts(g)) return 'Suggested amounts to start from: change them to yours. Nothing is charged until you save.';
  return 'Not changed yet: these are the values the app started with.';
}

/** The server names the costs form `[costs]` in its messages. */
const COSTS = '[costs]';
export const settingsText = (text: string) => text.replaceAll(COSTS, 'Settings');
/** The message as HTML, escaped, with that name as a link to the form. */
export const settingsLinks = (text: string) => escapeHtml(text).replaceAll(COSTS, '<a href="/ceo/settings?form=costs">Settings</a>');
