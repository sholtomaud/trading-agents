import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { StudyDetail } from '../../contract/types.ts';
import { agentLine, agentsText, batchesAndStudies, statement, studyChart, studyProgress, studyStatus, studyTitle } from '../src/services/study-view.ts';
import { batch, outcome } from './sim-fixture.ts';

const made = (average: number, won = 300) => ({ average, low: average - 500, high: average + 500, won });

const study: StudyDetail = {
  id: 2, created_at: '2027-01-01T07:00:00Z', state: 'done', error: null,
  plan: { funds: 1000, days: 365, randomness: 0.25, agents_per_room: 120, generations: 40, everyone: false }, costs: { monthly: 1000, salary: 900 },
  history: { first: '2021-05-29', last: '2025-05-16', held_first: '2025-05-17', held_last: '2026-11-30', coins: ['BTC', 'ETH'], recorded_for_tests: false },
  training: { agents: 360, share: 1, tried: 72000, tested: 400, passed: 2, trained_at: '2027-01-01T07:30:00Z' },
  finished: 1000, seconds_left: null, outcome: { ...outcome, runs: 1000, survived: 400 },
  floors: [
    { ...made(-200), id: 'directional', name: 'Directional', other: -50, agents: [
      { ...made(100), id: 'trend-r1-0003', name: 'trend · r1-0003', family: 'trend', agent: 'r1-0003', passed: true, traded: 900 },
      { ...made(-250), id: 'breakout-r2-0009', name: 'breakout · r2-0009', family: 'breakout', agent: 'r2-0009', passed: false, traded: 700 },
    ] },
    { ...made(300), id: 'market_neutral', name: 'Market-neutral', other: 0, agents: [
      { ...made(300), id: 'carry_btc_eth', name: 'carry', family: 'carry', agent: null, passed: true, traded: 1000 }] },
  ],
  spend: [{ label: 'Your salary', average: 9000 }, { label: 'Hosting', average: 1000 }],
  band: [[0, 20000, 20000, 20000], [365, 8000, 10000, 12000]],
  lines: [{ pick: 'typical', n: 5, points: [[0, 20000], [365, 10000]] }, { pick: 'best', n: 9, points: [[0, 20000], [365, 15000]] }],
};

describe('studies: in words', () => {
  test('each stage says what is happening and how long is left', () => {
    const at = (over: Partial<StudyDetail>) => studyStatus({ ...study, ...over });
    assert.match(at({ state: 'preparing', training: null }), /^Reading the recorded prices/);
    assert.strictEqual(at({ state: 'training', seconds_left: 600, training: { ...study.training!, share: 0.25, tried: 18000, passed: 1 } }),
      'Step 1 of 2: 360 agents are training on real prices. 18,000 strategies tried, 1 agent passed. About 10 minutes left.');
    assert.strictEqual(at({ state: 'simulating', finished: 250, seconds_left: 120 }), 'Step 2 of 2: 250 of 1,000 funds simulated. About 2 minutes left.');
    assert.strictEqual(at({}), 'All 1,000 funds simulated.');
    assert.strictEqual(at({ finished: 998 }), '998 of 1,000 funds simulated. 2 failed; the server’s log says why.');
    assert.strictEqual(at({ state: 'stopped', finished: 20 }), 'Stopped after 20 of 1,000 funds.');
    assert.strictEqual(at({ state: 'failed', error: 'No prices.' }), 'No prices.');
  });

  test('progress is how much of the stage is done', () => {
    assert.strictEqual(studyProgress({ ...study, state: 'training', training: { ...study.training!, share: 0.25 } }), 0.25);
    assert.strictEqual(studyProgress({ ...study, state: 'simulating', finished: 500 }), 0.5);
    assert.strictEqual(studyTitle(study), '1,000 simulated funds');
  });
});

describe('studies: where the money went', () => {
  const rows = statement(study);
  test('the average fund’s lines add up from its starting money to what was left', () => {
    const top = rows.filter((r) => r.kind !== 'agent');
    const total = top.at(-1)!;
    assert.deepStrictEqual([top[0].label, top[0].average, total.label], ['Starting money', 20000, 'Left at the end']);
    assert.strictEqual(top.slice(0, -1).reduce((t, r) => t + r.average, 0), total.average);
    assert.strictEqual(total.average, 20000 - 200 + 300 - 10000);
  });

  test('each floor is followed by its agents and what was made outside them', () => {
    assert.deepStrictEqual(rows.slice(1, 7).map((r) => [r.kind, r.label]), [
      ['floor', 'Directional floor'], ['agent', 'Agent r1-0003'], ['agent', 'Agent r2-0009'], ['agent', 'Hedges and the cost of moving money'],
      ['floor', 'Market-neutral floor'], ['agent', 'Starting strategy'],
    ]);
    assert.match(rows[3].sub, /Failed the final test, let in because you asked/);
    assert.strictEqual(rows[5].sub, 'No new agent passed');
    assert.strictEqual(rows[2].won, '300 of 1,000');
  });

  test('many agents: the ones that moved the money most, and the others together', () => {
    const agents = Array.from({ length: 24 }, (_, i) => ({ ...made(i + 1), id: `a${i}`, name: '', family: 'trend', agent: `r1-${i}`, passed: true, traded: 1 }));
    const r = statement({ ...study, floors: [{ ...made(300), id: 'directional', name: 'Directional', other: 0, agents }] }).filter((x) => x.kind === 'agent');
    assert.deepStrictEqual([r.length, r.at(-1)!.label, r.at(-1)!.average], [21, '4 other agents', 10]);
  });

  test('a floor nobody passed for says so', () => {
    const none = statement({ ...study, floors: [{ ...made(0, 0), id: 'directional', name: 'Directional', other: 0, agents: [] }] });
    assert.strictEqual(none[1].sub, 'No agent passed, so it held cash');
  });
});

describe('studies: the agents', () => {
  const agent = { id: 'r1-0003', room: 1, family: 'trend', generations: 40, tried: 200, score: 1.2, tests: 1, outcome: 'passed' as const, why: null };
  test('how far each got', () => {
    assert.strictEqual(agentLine(agent).result, 'Passed, trades in the funds');
    assert.strictEqual(agentLine({ ...agent, outcome: 'failed', why: 'Test Sharpe 0.20 < 1.00' }).result, 'Failed the final test');
    assert.strictEqual(agentLine({ ...agent, outcome: 'training', tests: 0 }).result, 'Not good enough for the final test');
    assert.strictEqual(agentLine({ ...agent, outcome: 'replaced' }).result, 'Stopped improving, was replaced');
  });

  test('one sentence says who learned on what', () => {
    assert.strictEqual(agentsText(study), '360 agents trained on real prices from May 29, 2021 to May 16, 2025 and tried 72,000 strategies. 400 reached the final test and 2 passed.');
  });
});

describe('studies: chart and list', () => {
  test('the band and the picked funds, the typical one in front', () => {
    const c = studyChart(study);
    assert.deepStrictEqual(c.band, [[0, 20000, 20000], [365, 8000, 12000]]);
    assert.deepStrictEqual(c.lines.map((l) => [l.end, l.role]), [['Best', 'second'], ['Typical', 'main']]);
  });

  test('studies and the older kind of simulation share one list, newest first', () => {
    const rows = batchesAndStudies([study], [batch]);
    assert.deepStrictEqual(rows.map((r) => r.href), ['/simulations/many/2', '/simulations/3']);
    assert.strictEqual(rows[0].open, '400 of 1,000');
  });
});
