import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Event } from '../../contract/types.ts';
import { filterEvents, hasOlder, kindLabel, kindOptions, liveSince, mergeEvents, oldestSeq } from '../src/services/events-view.ts';

const ev = (seq: number, kind: Event['kind'] = 'day_closed', trial_id: string | null = 'hourly_5x'): Event => ({
  seq,
  ts: '2026-12-16T00:00:00Z',
  kind,
  trial_id,
  message: `event ${seq}`,
});

describe('events view', () => {
  test('mergeEvents keeps one of each seq, newest first', () => {
    const merged = mergeEvents([ev(3), ev(2)], [ev(1), ev(2), ev(5)]);
    assert.deepStrictEqual(
      merged.map((e) => e.seq),
      [5, 3, 2, 1]
    );
  });

  test('filterEvents by trial and kind; empty means all', () => {
    const all = [ev(4, 'position_opened'), ev(3, 'day_closed', 'trend_1d'), ev(2, 'data_late', null), ev(1)];
    assert.strictEqual(filterEvents(all, {}).length, 4);
    assert.deepStrictEqual(
      filterEvents(all, { trial: 'hourly_5x' }).map((e) => e.seq),
      [4, 1]
    );
    assert.deepStrictEqual(
      filterEvents(all, { kind: 'day_closed' }).map((e) => e.seq),
      [3, 1]
    );
    assert.deepStrictEqual(
      filterEvents(all, { trial: 'hourly_5x', kind: 'day_closed' }).map((e) => e.seq),
      [1]
    );
    assert.deepStrictEqual(
      filterEvents(all, { trial: 'none' }).map((e) => e.seq),
      [2]
    );
  });

  test('paging: a full page may have older events, the oldest seq is the cursor', () => {
    assert.strictEqual(hasOlder([ev(3), ev(2)], 2), true);
    assert.strictEqual(hasOlder([ev(3)], 2), false);
    assert.strictEqual(oldestSeq([ev(5), ev(2), ev(9)]), 2);
    assert.strictEqual(oldestSeq([]), null);
  });

  test('kind labels and the filter options', () => {
    assert.strictEqual(kindLabel('day_closed'), 'Day closed');
    assert.strictEqual(kindLabel('funding_published'), 'Funding published');
    assert.strictEqual(kindOptions().length, 9);
    assert.deepStrictEqual(kindOptions()[0], { value: 'trial_started', label: 'Trial started' });
  });

  test('liveSince keeps the stream events newer than the first page loaded', () => {
    assert.deepStrictEqual(
      liveSince([ev(14), ev(15), ev(16), ev(17)], 16).map((e) => e.seq),
      [17]
    );
    assert.deepStrictEqual(liveSince([ev(1)], null), []);
  });
});
