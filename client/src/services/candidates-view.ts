/**
 * Strategies at scale (issue #10): paging the leaderboard (the first page is the top 100) and the
 * lab's candidates, every configuration the trainees scored. Candidates carry backtest numbers
 * only and are never ranked as strategies.
 */
import type { LabCandidateRow } from '../../../contract/types.ts';
import { sharpe } from './trainees-view.ts';

export const PAGE_SIZE = 100;

export interface PageInfo {
  /** 1-based first and last row shown; 0 and 0 when there are none. */
  from: number;
  to: number;
  total: number;
  /** Offsets of the previous and next pages, or null at either end. */
  prev: number | null;
  next: number | null;
  page: number;
  pages: number;
}

export function pageInfo(total: number, offset: number, limit: number): PageInfo {
  const from = total === 0 ? 0 : Math.min(offset + 1, total);
  const to = Math.min(offset + limit, total);
  return {
    from,
    to,
    total,
    prev: offset > 0 ? Math.max(0, offset - limit) : null,
    next: offset + limit < total ? offset + limit : null,
    page: Math.floor(offset / limit) + 1,
    pages: Math.max(1, Math.ceil(total / limit)),
  };
}

/** The leaderboard's heading: "Leaderboard" while everything fits, then "Top 100", then the range. */
export function strategiesPageTitle(offset: number, limit: number, total: number): string {
  if (total <= limit && offset === 0) return 'Leaderboard';
  if (offset === 0) return `Top ${limit}`;
  return `Strategies ${offset + 1}–${Math.min(offset + limit, total)}`;
}

export type CandidateShow = '' | 'validated' | 'tested';
export type CandidateSort = 'validation' | 'train' | 'newest' | 'oldest';

export interface CandidatesFilter {
  room?: string;
  family?: string;
  show?: CandidateShow;
  sort?: CandidateSort;
  offset?: number;
}

export const CANDIDATE_SHOW: [CandidateShow, string][] = [
  ['', 'Every candidate'],
  ['validated', 'Reached validation'],
  ['tested', 'Scored on the test window'],
];

export const CANDIDATE_SORTS: [CandidateSort, string][] = [
  ['validation', 'Validation Sharpe (backtest)'],
  ['train', 'Train Sharpe (backtest)'],
  ['newest', 'Newest'],
  ['oldest', 'Oldest'],
];

/** The query string for GET /api/lab/candidates, without the leading "?". */
export function candidatesQuery(f: CandidatesFilter): string {
  const q = new URLSearchParams();
  if (f.room) q.set('room', f.room);
  if (f.family) q.set('family', f.family);
  if (f.show === 'validated') q.set('validated', 'true');
  if (f.show === 'tested') q.set('tested', 'true');
  q.set('sort', f.sort ?? 'validation');
  q.set('limit', String(PAGE_SIZE));
  q.set('offset', String(f.offset ?? 0));
  return q.toString();
}

export interface CandidateView {
  href: string;
  name: string;
  agent: string;
  agentHref: string;
  room: string;
  family: string;
  params: string;
  symbols: string;
  train: string;
  validation: string;
  evaluations: string;
  stage: 'trained' | 'validated' | 'failed the gate' | 'graduated';
  strategyHref: string | null;
}


export function candidateRow(c: LabCandidateRow): CandidateView {
  const stage = c.graduated ? 'graduated' : c.tested ? 'failed the gate' : c.validation_sharpe !== null ? 'validated' : 'trained';
  return {
    href: `/strategies/candidates/${c.id}`,
    name: `${c.family} #${c.id}`,
    agent: c.agent_id,
    agentHref: `/trainees/${encodeURIComponent(c.agent_id)}`,
    room: c.room_id,
    family: c.family,
    params: c.params_summary,
    symbols: c.symbols.join(', '),
    train: sharpe(c.train_sharpe),
    validation: sharpe(c.validation_sharpe),
    evaluations: String(c.evaluations),
    stage,
    strategyHref: c.strategy_id ? `/strategies/${encodeURIComponent(c.strategy_id)}` : null,
  };
}
