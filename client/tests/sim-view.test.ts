import { test, describe } from 'node:test';
import assert from 'node:assert';
import {
  batchStatus, clockText, costsText, duration, endingText, lastHour, moneyStory, outcomeTiles, picks, Player, runRow,
  safetyText, sortedRuns, speedLabel,
} from '../src/services/sim-view.ts';
import { batch, outcome, replay, run, summary } from './sim-fixture.ts';

const at = (h: number) => new Player(replay).at(h);

describe('simulations: speed', () => {
  test('a speed says how long watching the whole run takes', () => {
    assert.strictEqual(speedLabel(100, 365), '100x (all 365 days in 3.7 days)');
    assert.strictEqual(speedLabel(100_000, 365), '100,000x (all 365 days in 5 minutes)');
    assert.strictEqual(duration(1), '1 second');
    assert.strictEqual(duration(3 * 3600), '3 hours');
  });
});

describe('simulations: a batch in words', () => {
  test('the owner reads how many lasted and what it would take to keep them open', () => {
    assert.strictEqual(safetyText(outcome, 365), '7 of 10 funds stayed open to the end. To keep at least 9 in 10 open for all 365 days, the fund needs $3,200 more from you.');
    assert.strictEqual(safetyText({ ...outcome, survived: 10, top_up: 0 }, 365), 'All 10 funds stayed open to the end. They needed no more money from you.');
    assert.strictEqual(safetyText({ ...outcome, survived: 9, top_up: 0 }, 365), '9 of 10 funds stayed open to the end. At least 9 in 10 needed no more money from you.');
    assert.strictEqual(safetyText({ ...outcome, runs: 1, survived: 1, top_up: 0 }, 365), 'The fund stayed open to the end. It needed no more money from you.');
  });

  test('the best ending is never shown without the typical and the worst, and says it is partly luck', () => {
    const labels = outcomeTiles(outcome, 365).map((t) => t.label);
    assert.ok(labels.indexOf('Typical ending') < labels.indexOf('Best ending') && labels.includes('Worst ending'));
    assert.match(outcomeTiles(outcome, 365).find((t) => t.label === 'Best ending')!.sub, /luck/);
  });

  test('status while it runs, when it is done and when it failed', () => {
    assert.strictEqual(batchStatus({ ...batch, state: 'running', finished: 3, seconds_left: 240 }), '3 of 10 runs finished, about 4 minutes left.');
    assert.strictEqual(batchStatus(batch), 'All 10 runs finished.');
    assert.strictEqual(batchStatus({ ...batch, plan: { ...batch.plan, runs: 1 } }), 'The run finished.');
    assert.strictEqual(batchStatus({ ...batch, state: 'failed', error: 'No prices.' }), 'No prices.');
  });

  test('runs: a finished one links to its replay, one under way shows its day', () => {
    assert.strictEqual(runRow(batch, run(4)).href, '/simulations/3/4');
    assert.strictEqual(runRow(batch, run(4)).pick, 'Best');
    const going = runRow(batch, run(7, { state: 'running', day: 73, summary: null }));
    assert.deepStrictEqual([going.href, going.stateText, going.progress, going.ended], [null, 'Day 73 of 365', 0.2, '—']);
    assert.strictEqual(runRow(batch, run(1, { summary: { ...summary, survived: false, days: 90 } })).how, 'Closed after 90 days');
  });

  test('most money first; a closed fund below one that lasted with less; unfinished last', () => {
    const b = { ...batch, runs: [
      run(1, { state: 'running', summary: null }),
      run(2, { summary: { ...summary, final: 700, survived: false, top_up: 900 } }),
      run(3, { summary: { ...summary, final: 650 } }),
      run(4),
    ] };
    assert.deepStrictEqual(sortedRuns(b).map((r) => r.n), [4, 3, 2, 1]);
  });

  test('picks: one button per run, even when one run is two of them', () => {
    assert.deepStrictEqual(picks({ ...outcome, runs: 2, picks: { best: 1, typical: 2, worst: 2 } }),
      [{ n: 1, label: 'Best' }, { n: 2, label: 'Typical, Worst' }]);
  });

  test('without costs in Settings it says so', () => {
    const s = { enabled: true, busy: false, workers: 0, max_workers: 3, start_capital: 20000, batches: [], defaults: batch.plan };
    assert.ok(costsText({ ...s, costs: { monthly: 0, salary: 0 } }).missing);
    assert.strictEqual(costsText({ ...s, costs: { monthly: 600, salary: 450 } }).text,
      'Each fund starts with $20,000 and pays $600 a month in costs, $450 of it your salary.');
  });
});

describe('simulations: replay', () => {
  test('the evening before: nothing made, nothing paid, agents at work', () => {
    const f = at(0);
    assert.deepStrictEqual([f.money, f.trading, f.costs, f.btc, f.day], [20000, 0, 0, 100, 0]);
    assert.strictEqual(f.training, 2);
    assert.deepStrictEqual(f.strategies, []);
    assert.deepStrictEqual(clockText(replay, 0), { day: 'Day 1 of 3', time: 'Dec 16, 2026, 00:00 UTC' });
  });

  test('money moves at the daily close, never between', () => {
    assert.strictEqual(at(23.9).money, 20000);
    assert.strictEqual(at(24).money, 19980);
    assert.strictEqual(at(47).money, 19980);
  });

  test('the parts add up: money is the start, plus trading, less costs; strategies and the rest make up trading', () => {
    for (const h of [0, 24, 50, 71, 72]) {
      const f = at(h);
      assert.strictEqual(f.money, 20000 + f.trading - f.costs);
      assert.ok(Math.abs(f.strategies.reduce((t, s) => t + s.made, 0) + f.other - f.trading) < 1e-9);
    }
  });

  test('a trade shows from its hour, and its result only once it is closed', () => {
    assert.strictEqual(at(29).tradesSoFar, 0);
    assert.deepStrictEqual(at(40).open.map((t) => [t.side, t.made]), [['Long', null]]);
    assert.deepStrictEqual(at(50).closed.map((t) => t.made), [-10]);
    assert.deepStrictEqual(at(72).open.map((t) => t.side), ['Short']);
  });

  test('agents: at work, passed, or replaced', () => {
    const f = at(48);
    assert.deepStrictEqual(f.rooms[0].agents.map((a) => [a.id, a.stage, a.working, a.score]),
      [['r1-0001', 'graduated', false, 0.5], ['r1-0002', 'training', true, 0.8]]);
    assert.strictEqual(f.gaveUp, 1);
    assert.strictEqual(at(12).rooms[0].agents.length, 2, 'an agent not born yet is not shown');
  });

  test('a strategy shows from the day it joined, with its state then', () => {
    assert.deepStrictEqual(at(24).strategies.map((s) => [s.status, s.inIt, s.made]), [['Proving itself', 0, 0]]);
    assert.deepStrictEqual(at(72).strategies.map((s) => [s.status, s.inIt, s.made]), [['Can be traded', 6000, 60]]);
  });

  test('events up to now, newest first, and the next thing to jump to', () => {
    const p = new Player(replay);
    assert.deepStrictEqual(p.events(24, 5).map((e) => e[2]), ['B', 'A']);
    assert.deepStrictEqual([0, 24, 30, 48, 50, 60].map((h) => p.next(h)), [24, 30, 48, 50, 60, 72]);
  });

  test('a closed fund stops on the day it closed', () => {
    const closed = { ...replay, closed: 2, summary: { ...summary, survived: false, days: 2, final: 19950, top_up: 400 } };
    assert.strictEqual(lastHour(closed), 48);
    const f = new Player(closed).at(999);
    assert.deepStrictEqual([f.day, f.over], [2, true]);
    assert.strictEqual(clockText(closed, 48).day, 'Day 2 of 3');
    assert.strictEqual(endingText(closed), 'The fund closed on day 2 with $19,950 left. $400 more from you would have kept it open to the end.');
  });

  test('where the money went adds up to the change in money', () => {
    const story = moneyStory(new Player(replay));
    assert.deepStrictEqual(story, [
      { label: 'trend A', amount: 60 }, { label: 'Hedges and the cost of moving money', amount: -10 },
      { label: 'Your salary', amount: -45 }, { label: 'Other costs', amount: -15 },
    ]);
    assert.strictEqual(story.reduce((t, l) => t + l.amount, 0), replay.nav[3] - replay.nav[0]);
  });
});
