"""Work package 4: seqs reserved for events (Refresher.apply) go out as those events' envelopes.

`Hub.next_seq()` reserves a seq; `publish(type, data, seq=n)` broadcasts under a reserved seq.
A snapshot carries the last seq *broadcast*, so a seq reserved but not yet sent never hides a
message from a client. A reserved seq left unpublished is skipped by the next plain publish:
clients see a gap and resync from a fresh snapshot, which is always safe.
"""
import asyncio
import datetime as dt
import json
import unittest

from trading_agents.models import Event, Status
from trading_agents.stream import Hub

TS = dt.datetime(2026, 12, 16, 0, 5, tzinfo=dt.timezone.utc)


def event(seq):
    return Event(seq=seq, ts=TS, kind='day_closed', trial_id='trend_1d', message=f'event {seq}')


def drain(q):
    out = []
    while not q.empty():
        out.append(json.loads(q.get_nowait()))
    return out


STATUS = Status(version='0', started_at=TS, data_as_of=None, feed='ok', next_refresh_at=None)


class ReservedSeqs(unittest.TestCase):
    def setUp(self):
        self.hub = Hub(start_seq=10, clock=lambda: TS)
        self.q = self.hub.subscribe()

    def test_an_event_goes_out_under_the_seq_reserved_for_it(self):
        a, b = self.hub.next_seq(), self.hub.next_seq()
        self.hub.publish('event', event(a), seq=a)
        self.hub.publish('event', event(b), seq=b)
        self.hub.publish('heartbeat', {})
        got = drain(self.q)
        self.assertEqual([(m['type'], m['seq']) for m in got], [('event', 11), ('event', 12), ('heartbeat', 13)])
        self.assertEqual([m['data']['seq'] for m in got[:2]], [11, 12])

    def test_a_snapshot_carries_the_last_seq_broadcast_not_the_last_reserved(self):
        self.hub.publish('heartbeat', {})
        self.hub.next_seq()
        self.assertEqual(self.hub.snapshot(STATUS, [], []).seq, 11)
        self.hub.publish('event', event(12), seq=12)
        self.assertEqual(self.hub.snapshot(STATUS, [], []).seq, 12)

    def test_a_seq_cannot_be_published_twice_or_before_it_is_reserved(self):
        s = self.hub.next_seq()
        self.hub.publish('event', event(s), seq=s)
        with self.assertRaises(ValueError):
            self.hub.publish('event', event(s), seq=s)
        with self.assertRaises(ValueError):
            self.hub.publish('event', event(s + 1), seq=s + 1)

    def test_an_abandoned_reservation_is_skipped_so_clients_resync(self):
        self.hub.next_seq()  # e.g. a refresh whose apply failed after numbering an event
        self.hub.publish('heartbeat', {})
        self.assertEqual([m['seq'] for m in drain(self.q)], [12])
        self.assertEqual(self.hub.snapshot(STATUS, [], []).seq, 12)

    def test_plain_publishes_are_unchanged(self):
        self.hub.publish('heartbeat', {})
        self.hub.publish('heartbeat', {})
        self.assertEqual([m['seq'] for m in drain(self.q)], [11, 12])


class HeartbeatAfterReservation(unittest.TestCase):
    def test_the_heartbeat_loop_survives_an_abandoned_reservation(self):
        async def main():
            hub = Hub(start_seq=0, clock=lambda: TS)
            q = hub.subscribe()
            hub.next_seq()
            task = asyncio.create_task(hub.heartbeat_loop(0.01))
            msg = json.loads(await asyncio.wait_for(q.get(), 2))
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            return msg

        self.assertEqual(asyncio.run(main())['seq'], 2)


if __name__ == '__main__':
    unittest.main()
