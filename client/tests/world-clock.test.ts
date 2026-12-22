import { test, describe } from 'node:test';
import assert from 'node:assert';
import {
  CRYPTO,
  EXCHANGES,
  HOURS_NOTE,
  clockText,
  exchange,
  marketStatus,
  sessionText,
  worldClock,
  zonedParts,
} from '../src/services/world-clock.ts';

const at = (iso: string) => new Date(iso);
const state = (id: string, iso: string) => marketStatus(exchange(id), at(iso)).state;

describe('zonedParts', () => {
  test('reads the wall clock in a time zone', () => {
    assert.deepStrictEqual(zonedParts(at('2026-12-16T09:30:05Z'), 'America/New_York'), {
      weekday: 3,
      hour: 4,
      minute: 30,
      second: 5,
    });
    // Monday morning in Tokyo while it is still Sunday in UTC.
    assert.deepStrictEqual(zonedParts(at('2026-12-20T23:00:00Z'), 'Asia/Tokyo'), {
      weekday: 1,
      hour: 8,
      minute: 0,
      second: 0,
    });
  });

  test('midnight is hour 0, not 24', () => {
    assert.strictEqual(zonedParts(at('2026-12-16T00:00:00Z'), 'UTC').hour, 0);
  });
});

describe('clockText', () => {
  test('24-hour time with or without seconds', () => {
    assert.strictEqual(clockText(at('2026-12-16T09:30:05Z'), 'UTC'), '09:30:05');
    assert.strictEqual(clockText(at('2026-12-16T09:30:05Z'), 'Asia/Tokyo', false), '18:30');
    assert.strictEqual(clockText(at('2026-12-16T00:00:00Z'), 'UTC'), '00:00:00');
  });
});

describe('the exchanges', () => {
  test('New York, London, Frankfurt, Tokyo, Hong Kong and Sydney, in that order', () => {
    assert.deepStrictEqual(
      EXCHANGES.map((e) => e.code),
      ['NYSE', 'LSE', 'XETRA', 'TSE', 'HKEX', 'ASX']
    );
  });

  test('an unknown id throws', () => {
    assert.throws(() => exchange('nope'), /nope/);
  });

  test('session text lists the lunch break', () => {
    assert.strictEqual(sessionText(exchange('tse')), '09:00–11:30, 12:30–15:30 local');
    assert.strictEqual(sessionText(exchange('nyse')), '09:30–16:00 local');
  });

  test('the hours note says holidays are not included', () => {
    assert.match(HOURS_NOTE, /regular hours/i);
    assert.match(HOURS_NOTE, /holidays not included/i);
  });
});

describe('marketStatus on a weekday (Wed 2026-12-16, winter)', () => {
  test('09:30 UTC: London and Frankfurt open, the rest closed', () => {
    const t = '2026-12-16T09:30:00Z';
    assert.strictEqual(state('nyse', t), 'closed'); // 04:30 EST
    assert.strictEqual(state('lse', t), 'open'); // 09:30 GMT
    assert.strictEqual(state('xetra', t), 'open'); // 10:30 CET
    assert.strictEqual(state('tse', t), 'closed'); // 18:30 JST
    assert.strictEqual(state('hkex', t), 'closed'); // 17:30 HKT
    assert.strictEqual(state('asx', t), 'closed'); // 20:30 AEDT
  });

  test('open is inclusive, close is exclusive', () => {
    assert.strictEqual(state('nyse', '2026-12-16T14:29:59Z'), 'closed');
    assert.strictEqual(state('nyse', '2026-12-16T14:30:00Z'), 'open');
    assert.strictEqual(state('nyse', '2026-12-16T20:59:59Z'), 'open');
    assert.strictEqual(state('nyse', '2026-12-16T21:00:00Z'), 'closed');
    assert.strictEqual(state('xetra', '2026-12-16T16:29:00Z'), 'open'); // 17:29 CET
    assert.strictEqual(state('xetra', '2026-12-16T16:30:00Z'), 'closed'); // 17:30 CET
    assert.strictEqual(state('lse', '2026-12-16T16:29:00Z'), 'open'); // 16:29 GMT
    assert.strictEqual(state('lse', '2026-12-16T16:30:00Z'), 'closed');
  });

  test('says why it is closed', () => {
    assert.strictEqual(marketStatus(exchange('nyse'), at('2026-12-16T09:30:00Z')).reason, 'before_open');
    assert.strictEqual(marketStatus(exchange('tse'), at('2026-12-16T09:30:00Z')).reason, 'after_close');
    assert.strictEqual(marketStatus(exchange('lse'), at('2026-12-16T09:30:00Z')).reason, 'session');
  });
});

describe('lunch breaks', () => {
  test('Tokyo closes 11:30 to 12:30 JST', () => {
    assert.strictEqual(state('tse', '2026-12-16T02:29:00Z'), 'open'); // 11:29
    assert.strictEqual(state('tse', '2026-12-16T02:30:00Z'), 'lunch'); // 11:30
    assert.strictEqual(state('tse', '2026-12-16T03:00:00Z'), 'lunch'); // 12:00
    assert.strictEqual(state('tse', '2026-12-16T03:30:00Z'), 'open'); // 12:30
    assert.strictEqual(state('tse', '2026-12-16T06:29:00Z'), 'open'); // 15:29
    assert.strictEqual(state('tse', '2026-12-16T06:30:00Z'), 'closed'); // 15:30
  });

  test('Hong Kong closes 12:00 to 13:00 HKT', () => {
    assert.strictEqual(state('hkex', '2026-12-16T03:59:00Z'), 'open'); // 11:59
    assert.strictEqual(state('hkex', '2026-12-16T04:00:00Z'), 'lunch'); // 12:00
    assert.strictEqual(state('hkex', '2026-12-16T04:30:00Z'), 'lunch'); // 12:30
    assert.strictEqual(state('hkex', '2026-12-16T05:00:00Z'), 'open'); // 13:00
    assert.strictEqual(state('hkex', '2026-12-16T08:00:00Z'), 'closed'); // 16:00
  });

  test('before the morning session is not lunch', () => {
    assert.strictEqual(state('tse', '2026-12-15T23:59:00Z'), 'closed'); // 08:59 JST
    assert.strictEqual(state('tse', '2026-12-16T00:00:00Z'), 'open'); // 09:00 JST
  });

  test('an exchange without a lunch break never reports one', () => {
    for (let h = 0; h < 24; h++) {
      const iso = `2026-12-16T${String(h).padStart(2, '0')}:15:00Z`;
      for (const id of ['nyse', 'lse', 'xetra', 'asx']) assert.notStrictEqual(state(id, iso), 'lunch', `${id} ${iso}`);
    }
  });
});

describe('weekends', () => {
  test('Saturday and Sunday are closed all day, by local date', () => {
    for (let h = 0; h < 24; h++) {
      for (const day of ['19', '20']) {
        const iso = `2026-12-${day}T${String(h).padStart(2, '0')}:00:00Z`;
        assert.strictEqual(state('nyse', iso), 'closed', iso);
        assert.strictEqual(state('lse', iso), 'closed', iso);
      }
    }
    assert.strictEqual(marketStatus(exchange('nyse'), at('2026-12-19T15:00:00Z')).reason, 'weekend');
  });

  test('Tokyo and Sydney open on Monday while it is Sunday in UTC', () => {
    assert.strictEqual(state('tse', '2026-12-20T00:30:00Z'), 'closed'); // Sun 09:30 JST
    assert.strictEqual(state('tse', '2026-12-21T00:30:00Z'), 'open'); // Mon 09:30 JST
    assert.strictEqual(state('asx', '2026-12-20T23:30:00Z'), 'open'); // Mon 10:30 AEDT
  });

  test('Friday evening in New York is Saturday in Sydney', () => {
    assert.strictEqual(state('nyse', '2026-12-18T20:00:00Z'), 'open'); // Fri 15:00 EST
    assert.strictEqual(state('asx', '2026-12-18T20:00:00Z'), 'closed'); // Sat 07:00 AEDT
  });
});

describe('daylight saving time', () => {
  test('New York moves to EDT on 2026-03-08: the open moves from 14:30 to 13:30 UTC', () => {
    assert.strictEqual(state('nyse', '2026-03-06T13:30:00Z'), 'closed'); // Fri 08:30 EST
    assert.strictEqual(state('nyse', '2026-03-06T14:30:00Z'), 'open'); // Fri 09:30 EST
    assert.strictEqual(state('nyse', '2026-03-09T13:30:00Z'), 'open'); // Mon 09:30 EDT
    assert.strictEqual(state('nyse', '2026-03-09T20:00:00Z'), 'closed'); // Mon 16:00 EDT
  });

  test('London stays on GMT until 2026-03-29, then BST', () => {
    assert.strictEqual(state('lse', '2026-03-27T07:30:00Z'), 'closed'); // Fri 07:30 GMT
    assert.strictEqual(state('lse', '2026-03-30T07:30:00Z'), 'open'); // Mon 08:30 BST
    assert.strictEqual(state('lse', '2026-03-30T15:30:00Z'), 'closed'); // Mon 16:30 BST
  });

  test('Frankfurt follows the EU change on the same day', () => {
    assert.strictEqual(state('xetra', '2026-03-27T08:00:00Z'), 'open'); // Fri 09:00 CET
    assert.strictEqual(state('xetra', '2026-03-30T06:30:00Z'), 'closed'); // Mon 08:30 CEST
    assert.strictEqual(state('xetra', '2026-03-30T07:00:00Z'), 'open'); // Mon 09:00 CEST
  });

  test('Sydney leaves daylight time on 2026-04-05: the open moves from 23:00 to 00:00 UTC', () => {
    assert.strictEqual(state('asx', '2026-04-02T23:30:00Z'), 'open'); // Fri 10:30 AEDT
    assert.strictEqual(state('asx', '2026-04-05T23:30:00Z'), 'closed'); // Mon 09:30 AEST
    assert.strictEqual(state('asx', '2026-04-06T00:00:00Z'), 'open'); // Mon 10:00 AEST
  });

  test('Tokyo and Hong Kong have no daylight time', () => {
    assert.strictEqual(state('tse', '2026-07-15T00:00:00Z'), 'open'); // 09:00 JST
    assert.strictEqual(state('hkex', '2026-07-15T01:30:00Z'), 'open'); // 09:30 HKT
  });
});

describe('worldClock', () => {
  test('local, UTC, every exchange and crypto, for one instant', () => {
    const c = worldClock(at('2026-12-16T09:30:00Z'), 'Australia/Sydney');
    assert.deepStrictEqual(c.local, { label: 'Local', time: '20:30:00', zone: 'Australia/Sydney' });
    assert.deepStrictEqual(c.utc, { label: 'UTC', time: '09:30:00', zone: 'UTC' });
    assert.deepStrictEqual(
      c.markets.map((m) => [m.code, m.time, m.state]),
      [
        ['NYSE', '04:30', 'closed'],
        ['LSE', '09:30', 'open'],
        ['XETRA', '10:30', 'open'],
        ['TSE', '18:30', 'closed'],
        ['HKEX', '17:30', 'closed'],
        ['ASX', '20:30', 'closed'],
      ]
    );
    assert.strictEqual(c.markets[0].title, 'New York (NYSE) 04:30, closed (opens 09:30 local). Regular hours, holidays not included.');
    assert.strictEqual(c.markets[1].stateText, 'open');
    assert.deepStrictEqual(CRYPTO, { code: 'Crypto', stateText: '24/7', title: 'Crypto trades around the clock, every day.' });
  });

  test('lunch and weekend titles', () => {
    const lunch = worldClock(at('2026-12-16T03:00:00Z'), 'UTC').markets.find((m) => m.code === 'TSE')!;
    assert.strictEqual(lunch.stateText, 'lunch');
    assert.match(lunch.title, /lunch break \(reopens 12:30 local\)/);
    const weekend = worldClock(at('2026-12-19T15:00:00Z'), 'UTC').markets[0];
    assert.match(weekend.title, /closed for the weekend/);
  });
});
