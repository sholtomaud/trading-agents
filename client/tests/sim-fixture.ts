/** A small made-up simulation for the view tests: three days, one strategy, two agents. */
import type { SimBatchDetail, SimOutcome, SimReplay, SimRun, SimSummary } from '../../contract/types.ts';

export const outcome: SimOutcome = {
  runs: 10, survived: 7, start_capital: 20000, worst: 1500, low: 2000, typical: 12000, high: 21000, best: 24000,
  made_money: 6, covered_costs: 2, beat_bitcoin: 4, typical_trading: 300, typical_costs: 8000, typical_held_bitcoin: 13000,
  top_up: 3200, trials: 48000, picks: { best: 4, typical: 2, worst: 9 },
};

export const summary: SimSummary = {
  start_capital: 20000, final: 19990, survived: true, closed_on: null, days: 3, lowest: 19950, highest: 20000, trading: 50,
  costs: 60, top_up: 0, held_bitcoin: 20500, trials: 40, graduates: 1, trades: 2, best_strategy: 'trend A', seed: 1, seconds: 2,
};

export const replay: SimReplay = {
  batch: 3, n: 2, start: '2026-12-16', days: 3, closed: null, close_level: 600,
  nav: [20000, 19980, 19950, 19990], nav_if_kept_open: [20000, 19980, 19950, 19990], costs: [0, 20, 40, 60],
  costs_monthly: { monthly: 600, salary: 450 }, btc: [100, 110, 105, 120],
  btc_hours: Array.from({ length: 72 }, (_, i) => 100 + i), hold: [20000, 20100, 20200, 20500],
  floors: [], other_made: -10, traders: [],
  strategies: [
    { id: 's1', name: 'trend A', floor: 'directional', family: 'trend', source: 'lab', agent: 'r1-0001', symbols: ['BTCUSDT'],
      joined: 1, states: [[1, 'warming_up'], [2, 'active']], held: [[2, 5000, -10], [3, 6000, 70]], made: 60, trades: 2 },
  ],
  trades: [[30, 50, 0, 1, 1000, -10], [60, null, 0, -1, 2000, null]], trade_count: 2,
  agents: [
    { id: 'r1-0001', room: 'room-1', family: 'trend', born: 0, generations: [[0, 0.5]], ended: 1, outcome: 'graduated', strategy: 's1' },
    { id: 'r1-0002', room: 'room-1', family: 'breakout', born: 0, generations: [[0, null], [2, 0.8]], ended: null, outcome: null, strategy: null },
    { id: 'r1-0003', room: 'room-1', family: 'breakout', born: 1, generations: [[1, 0.1]], ended: 2, outcome: 'retired', strategy: null },
  ],
  trials: [0, 10, 25, 40], graduates: [0, 1, 1, 1], rooms: [{ id: 'room-1', name: 'Room 1', families: ['trend', 'breakout'] }],
  drawn_from: ['2024-01-01', '2025-01-01'],
  events: [[0, 'joined', 'A'], [1, 'graduated', 'B'], [2, 'traded', 'C']], summary, outcome,
};

export const run = (n: number, over: Partial<SimRun> = {}): SimRun => ({
  n, state: 'done', day: 3, trials: 40, graduates: 1, summary, curve: [[0, 20000], [3, 19990]], error: null, ...over,
});

export const batch: SimBatchDetail = {
  id: 3, created_at: '2026-12-16T09:00:00Z', state: 'done', error: null,
  plan: { runs: 10, days: 365, randomness: 0.25, agents_per_room: 6, seed: 5 }, costs: { monthly: 600, salary: 450 },
  history: null, finished: 10, failed: 0, seconds_left: null, outcome, runs: [run(2), run(4)],
};
