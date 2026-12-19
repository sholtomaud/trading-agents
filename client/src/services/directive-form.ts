/**
 * The directive form: its types, scopes and parameter fields, turning the form's strings into a
 * DirectiveIn (or saying what is wrong), and the directive list in words.
 */
import type { Directive, DirectiveIn } from '../../../contract/types.ts';

export type DirectiveType = DirectiveIn['type'];
export type ScopeKind = NonNullable<DirectiveIn['scope_kind']>;

export interface FieldSpec {
  name: string;
  label: string;
  kind: 'number' | 'text' | 'list' | 'textarea';
  required: boolean;
  help: string;
  placeholder?: string;
  step?: string;
  /** Parses and checks the raw string: the value to send, or an error message. */
  parse: (raw: string) => { value?: unknown; error?: string };
}

export interface TypeSpec {
  value: DirectiveType;
  label: string;
  help: string;
  enforced: boolean;
  fields: FieldSpec[];
}

const num = (raw: string): number | null => {
  const s = raw.trim();
  if (s === '') return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
};

function number(test: (n: number) => boolean, error: string): FieldSpec['parse'] {
  return (raw) => {
    const n = num(raw);
    return n !== null && test(n) ? { value: n } : { error };
  };
}

function list(clean: (s: string) => string, valid: RegExp, what: string): FieldSpec['parse'] {
  return (raw) => {
    const items = [...new Set(raw.split(/[\s,]+/).map(clean).filter(Boolean))];
    if (!items.length) return { error: `List at least one ${what}.` };
    const bad = items.find((s) => !valid.test(s));
    return bad ? { error: `“${bad}” is not a valid ${what}.` } : { value: items };
  };
}

const optionalText: FieldSpec['parse'] = (raw) => (raw.trim() ? { value: raw.trim() } : {});

export const DIRECTIVE_TYPES: TypeSpec[] = [
  {
    value: 'solvency',
    label: 'Solvency',
    help: 'Liquid capital must cover this many months of operating costs. Allocations that would breach the reserve are refused.',
    enforced: true,
    fields: [
      {
        name: 'reserve_months',
        label: 'Reserve (months of costs)',
        kind: 'number',
        step: '0.5',
        required: true,
        help: 'For example 6.',
        parse: number((n) => n > 0, 'Enter a number of months above 0.'),
      },
    ],
  },
  {
    value: 'long_hold',
    label: 'Long hold',
    help: 'A long-horizon holding may sit at a loss only while the chance of a gain by its horizon stays above the threshold, and only with capital outside the reserve.',
    enforced: true,
    fields: [
      {
        name: 'min_p_gain',
        label: 'Minimum chance of a gain (0 to 1)',
        kind: 'number',
        step: '0.05',
        required: true,
        help: '0.6 means a 60% chance.',
        parse: number((n) => n > 0 && n < 1, 'Enter a probability between 0 and 1, e.g. 0.6.'),
      },
      {
        name: 'horizon_days',
        label: 'Horizon (days)',
        kind: 'number',
        step: '1',
        required: true,
        help: 'Five years is 1825.',
        parse: number((n) => Number.isInteger(n) && n >= 1, 'Enter a whole number of days, 1 or more.'),
      },
      {
        name: 'strategy',
        label: 'Strategy id (optional)',
        kind: 'text',
        required: false,
        help: 'Leave empty for every long holding in scope.',
        parse: optionalText,
      },
    ],
  },
  {
    value: 'max_gross_leverage',
    label: 'Max gross leverage',
    help: 'Tightens the gross leverage limit from the .ini. It can only tighten it.',
    enforced: true,
    fields: [
      {
        name: 'value',
        label: 'Maximum gross leverage (×)',
        kind: 'number',
        step: '0.1',
        required: true,
        help: 'For example 1.5.',
        parse: number((n) => n > 0, 'Enter a leverage above 0.'),
      },
    ],
  },
  {
    value: 'max_drawdown',
    label: 'Max drawdown',
    help: 'Tightens the drawdown limit from the .ini. It can only tighten it.',
    enforced: true,
    fields: [
      {
        name: 'value',
        label: 'Maximum drawdown (fraction, 0 to 1)',
        kind: 'number',
        step: '0.01',
        required: true,
        help: '0.2 means 20%.',
        parse: number((n) => n > 0 && n < 1, 'Enter a fraction between 0 and 1, e.g. 0.2 for 20%.'),
      },
    ],
  },
  {
    value: 'symbol_ban',
    label: 'Symbol ban',
    help: 'Traders skip these symbols and the lab stops spawning strategies on them.',
    enforced: true,
    fields: [
      {
        name: 'symbols',
        label: 'Symbols',
        kind: 'list',
        required: true,
        help: 'Separated by commas, e.g. ETHUSDT.',
        placeholder: 'ETHUSDT',
        parse: list((s) => s.trim().toUpperCase(), /^[A-Z0-9]{2,20}$/, 'symbol'),
      },
    ],
  },
  {
    value: 'family_ban',
    label: 'Family ban',
    help: 'Traders skip strategies of these families and the lab stops spawning them.',
    enforced: true,
    fields: [
      {
        name: 'families',
        label: 'Strategy families',
        kind: 'list',
        required: true,
        help: 'Separated by commas, e.g. velez_gate.',
        placeholder: 'velez_gate',
        parse: list((s) => s.trim().toLowerCase(), /^[a-z0-9_]+$/, 'family'),
      },
    ],
  },
  {
    value: 'cost_budget',
    label: 'Cost budget',
    help: 'Caps token and compute spend; the pool and the assistant slow down at the cap.',
    enforced: true,
    fields: [
      {
        name: 'monthly_usd',
        label: 'Monthly budget (USD)',
        kind: 'number',
        step: '1',
        required: true,
        help: 'For example 250.',
        parse: number((n) => n >= 0, 'Enter an amount in dollars, 0 or more.'),
      },
    ],
  },
  {
    value: 'note',
    label: 'Note',
    help: 'Not enforced: agents are numeric programs. Shown to people and to the assistant.',
    enforced: false,
    fields: [
      {
        name: 'text',
        label: 'Note',
        kind: 'textarea',
        required: true,
        help: 'What you want everyone to know.',
        parse: (raw) => (raw.trim() ? { value: raw.trim() } : { error: 'Write the note.' }),
      },
    ],
  },
];

export const SCOPE_KINDS: { value: ScopeKind; label: string }[] = [
  { value: 'fund', label: 'The whole fund' },
  { value: 'floor', label: 'Floor' },
  { value: 'trader', label: 'Trader' },
  { value: 'strategy', label: 'Strategy' },
  { value: 'room', label: 'Lab room' },
];

const typeSpec = (t: string) => DIRECTIVE_TYPES.find((s) => s.value === t);
export const fieldsFor = (t: string): FieldSpec[] => typeSpec(t)?.fields ?? [];
export const typeLabel = (t: string) => typeSpec(t)?.label ?? t;

export interface DirectiveForm {
  type: string;
  scope_kind: string;
  scope_id: string;
  /** Raw strings by field name. */
  params: Record<string, string>;
  reason: string;
  /** `YYYY-MM-DD` or empty. */
  expires: string;
}

export type Built = { ok: true; body: DirectiveIn } | { ok: false; errors: Record<string, string> };

function validDate(s: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const d = new Date(`${s}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === s;
}

/** The request body, or an error message per field (keys: field names, scope_id, reason, expires, type). */
export function buildDirective(f: DirectiveForm, now: Date): Built {
  const errors: Record<string, string> = {};
  const spec = typeSpec(f.type);
  if (!spec) return { ok: false, errors: { type: 'Choose a directive type.' } };

  const params: Record<string, unknown> = {};
  for (const field of spec.fields) {
    const r = field.parse(f.params[field.name] ?? '');
    if (r.error) errors[field.name] = r.error;
    else if (r.value !== undefined) params[field.name] = r.value;
  }

  const scope = SCOPE_KINDS.find((s) => s.value === f.scope_kind)?.value ?? 'fund';
  const scopeId = f.scope_id.trim();
  if (scope !== 'fund' && !scopeId) errors.scope_id = `Name the ${scope} this applies to.`;

  const reason = f.reason.trim();
  if (!reason) errors.reason = 'Give the reason in your own words.';

  let expires: string | null = null;
  const e = f.expires.trim();
  if (e) {
    if (!validDate(e)) errors.expires = 'Enter a date as YYYY-MM-DD.';
    else if (e <= now.toISOString().slice(0, 10)) errors.expires = 'The expiry must be after today.';
    else expires = `${e}T00:00:00Z`;
  }

  if (Object.keys(errors).length) return { ok: false, errors };
  return {
    ok: true,
    body: { type: spec.value, scope_kind: scope, scope_id: scope === 'fund' ? null : scopeId, params, reason, expires_at: expires },
  };
}

export function scopeText(kind: string, id: string | null): string {
  if (kind === 'fund') return 'The whole fund';
  const label = SCOPE_KINDS.find((s) => s.value === kind)?.label ?? kind;
  return id ? `${label}: ${id}` : label;
}

export interface DirectiveRow {
  id: number;
  type: string;
  scope: string;
  summary: string;
  reason: string;
  issued: string;
  expires: string;
  enforcement: string;
  active: boolean;
  state: string;
}

const when = (iso: string) => `${iso.slice(0, 10)} ${iso.slice(11, 16)} UTC`;

/** Active first, then revoked or expired; each newest first. */
export function directiveRows(list: Directive[]): DirectiveRow[] {
  return list
    .slice()
    .sort((a, b) => Number(b.active) - Number(a.active) || (a.issued_at < b.issued_at ? 1 : a.issued_at > b.issued_at ? -1 : 0))
    .map((d) => ({
      id: d.id,
      type: typeLabel(d.type),
      scope: scopeText(d.scope_kind, d.scope_id),
      summary: d.summary,
      reason: d.reason,
      issued: when(d.issued_at),
      expires: d.expires_at ? d.expires_at.slice(0, 10) : 'no expiry',
      enforcement: d.enforced ? 'Enforced' : 'Note (not enforced)',
      active: d.active,
      state: d.active
        ? 'Active'
        : d.revoked_at
          ? `Revoked ${d.revoked_at.slice(0, 10)}`
          : d.expires_at
            ? `Expired ${d.expires_at.slice(0, 10)}`
            : 'Inactive',
    }));
}
