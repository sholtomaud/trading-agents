"""Neuroevolution on one perpetual: a small network whose topology evolves along with its weights.

This is NEAT's idea (Stanley and Miikkulainen, 2002) fitted to the lab's (1 + lambda) search: the
genome is a network, it starts as small as it can be (one to three inputs wired straight to the
output, no hidden nodes), and mutation can add a link, add a node by splitting a link, switch a
link off or on, and nudge weights and biases. So an agent of this family changes its own
architecture as it learns, and only keeps a bigger network when the bigger network scores better.

What is left out of NEAT, on purpose: crossover and its innovation numbers, and speciation. An agent
here has one parent, so there is nothing to cross; the room's diversity archive and novelty bonus
do the job speciation does in NEAT (protect new structure while its weights are still poor).

The network (params['net']):

    nodes   [[id, depth, bias], ...]   the output (id K, depth 1.0) and hidden nodes (id > K, 0 < depth < 1)
    conns   [[src, dst, weight, on], ...]
    inputs  ids 0 .. K-1 at depth 0, one per FEATURES entry (not stored)

A link always runs from a smaller depth to a larger one, so the network is feed-forward by
construction and evaluates in one pass in depth order. Every node is tanh.

Inputs at each bar's close, from data up to that close, each squashed into [-1, 1]:

    ret_1, ret_4, ret_24, ret_96   log return over k bars / (per-bar vol of the last 48 bars x sqrt(k))
    zscore_48                      (close - mean of 48 closes) / their std
    vol_ratio                      log(vol of the last 12 returns / vol of the last 96)
    range_96                       where the close sits between the low and high of the last 96 closes

Trading: flat -> long when the output is above `entry`, short below -`entry` (unless direction is
'long'); a long exits when the output falls below `exit` (a short when it rises above -`exit`), and
reverses straight away if it is past the opposite entry. Size targets volatility as the other perp
families do. Fees, slippage and funding are charged by the simulator (simulator.py).
"""
from __future__ import annotations

import numpy as np

from . import simulator as S
from .base import Choice, Float, Int
from .perp import PerpMethod

FEATURES = ('ret_1', 'ret_4', 'ret_24', 'ret_96', 'zscore_48', 'vol_ratio', 'range_96')
K = len(FEATURES)
OUTPUT = K
WARMUP = 100                 # bars before every feature is defined (96-bar windows on returns)
MAX_HIDDEN = 8
MAX_CONNS = 40
MAX_WEIGHT = 4.0
DECIMALS = 6

# Mutation rates at strength 1.
P_WEIGHT = 0.8               # each link's weight (and each node's bias) is nudged with this chance
P_RESET = 0.1                # ... or drawn afresh with this one
P_ADD_LINK = 0.3
P_ADD_NODE = 0.15
P_TOGGLE = 0.05
P_DROP = 0.05                # remove one switched-off link, so dead structure does not pile up


def _r(x: float) -> float:
    return round(float(x), DECIMALS) + 0.0


# ----------------------------------------------------------------------------- inputs and forward pass

def features(bars: np.ndarray) -> np.ndarray:
    """(n, K) inputs, NaN where a window is not yet full or degenerate. Causal: row i reads rows <= i."""
    c = bars[:, 4]
    n = len(c)
    lc = np.log(c)
    lr = np.r_[np.nan, np.diff(lc)]
    out = np.full((n, K), np.nan)
    with np.errstate(divide='ignore', invalid='ignore'):
        sigma = S.rolling_std(lr, 48)
        for j, k in enumerate((1, 4, 24, 96)):
            r = np.full(n, np.nan)
            r[k:] = lc[k:] - lc[:-k]
            out[:, j] = np.tanh(r / (sigma * np.sqrt(k)) / 3)
        sd = S.rolling_std(c, 48)
        out[:, 4] = np.tanh((c - S.rolling_mean(c, 48)) / sd / 3)
        out[:, 5] = np.tanh(np.log(S.rolling_std(lr, 12) / S.rolling_std(lr, 96)))
        hi = np.full(n, np.nan)
        lo = np.full(n, np.nan)
        if n >= 96:
            win = np.lib.stride_tricks.sliding_window_view(c, 96)
            hi[95:], lo[95:] = win.max(axis=1), win.min(axis=1)
        out[:, 6] = 2 * (c - lo) / (hi - lo) - 1
    out[~np.isfinite(out)] = np.nan
    return out


def _depths(net: dict) -> dict[int, float]:
    d = {i: 0.0 for i in range(K)}
    d.update({int(nid): float(depth) for nid, depth, _ in net['nodes']})
    return d


def forward(net: dict, x: np.ndarray) -> np.ndarray:
    """The output node's value for each row of inputs `x` (n, K)."""
    acts = {i: x[:, i] for i in range(K)}
    inbound: dict[int, list] = {}
    for src, dst, w, on in net['conns']:
        if on:
            inbound.setdefault(int(dst), []).append((int(src), float(w)))
    for nid, _, bias in sorted(net['nodes'], key=lambda n: n[1]):
        z = np.full(len(x), float(bias))
        for src, w in inbound.get(int(nid), ()):
            z = z + w * acts[src]
        acts[int(nid)] = np.tanh(z)
    return acts[OUTPUT]


def complexity(params: dict) -> tuple[int, int]:
    """(hidden nodes, links switched on): the size of the architecture an agent has evolved."""
    net = params['net']
    return len(net['nodes']) - 1, sum(1 for c in net['conns'] if c[3])


# ----------------------------------------------------------------------------- topology mutations

def _copy(net: dict) -> dict:
    return dict(nodes=[list(n) for n in net['nodes']], conns=[list(c) for c in net['conns']])


def add_node(net: dict, index: int) -> dict:
    """Split link `index`: it is switched off, and a new node takes its place with an incoming weight of 1
    and the old weight outgoing, so the network computes nearly what it did (NEAT's add-node)."""
    net = _copy(net)
    src, dst, w, _ = net['conns'][index]
    depth = _depths(net)
    nid = max([OUTPUT] + [int(n[0]) for n in net['nodes']]) + 1
    net['conns'][index][3] = False
    net['nodes'].append([nid, _r((depth[src] + depth[dst]) / 2), 0.0])
    net['conns'] += [[src, nid, 1.0, True], [nid, dst, w, True]]
    return net


def _free_pairs(net: dict) -> list[tuple[int, int]]:
    depth = _depths(net)
    have = {(int(c[0]), int(c[1])) for c in net['conns']}
    srcs = [i for i in depth if i != OUTPUT]
    dsts = [i for i in depth if i >= K]
    return [(a, b) for a in srcs for b in dsts if depth[a] < depth[b] and (a, b) not in have]


def _weight(rng) -> float:
    return _r(np.clip(rng.normal(0, 1.0), -MAX_WEIGHT, MAX_WEIGHT))


def _nudge(x, rng, strength) -> float:
    """A weight or bias after mutation: drawn afresh, nudged, or left as it is."""
    p_reset = min(1.0, P_RESET * strength)
    p_nudge = min(1.0 - p_reset, P_WEIGHT)
    u = rng.random()
    if u < p_reset:
        return _weight(rng)
    if u < p_reset + p_nudge:
        return _r(np.clip(x + rng.normal(0, 0.3 * strength), -MAX_WEIGHT, MAX_WEIGHT))
    return _r(x)


def mutate_net(net: dict, rng: np.random.Generator, strength: float = 1.0) -> dict:
    net = _copy(net)
    for c in net['conns']:
        c[2] = _nudge(c[2], rng, strength)
    for n in net['nodes']:
        n[2] = _nudge(n[2], rng, strength)
    if rng.random() < min(1.0, P_TOGGLE * strength) and net['conns']:
        c = net['conns'][int(rng.integers(len(net['conns'])))]
        c[3] = not c[3]
    if rng.random() < min(1.0, P_DROP * strength):
        off = [i for i, c in enumerate(net['conns']) if not c[3]]
        if off:
            del net['conns'][off[int(rng.integers(len(off)))]]
    if rng.random() < min(1.0, P_ADD_LINK * strength) and len(net['conns']) < MAX_CONNS:
        free = _free_pairs(net)
        if free:
            a, b = free[int(rng.integers(len(free)))]
            net['conns'].append([a, b, _weight(rng), True])
    if (rng.random() < min(1.0, P_ADD_NODE * strength) and len(net['nodes']) - 1 < MAX_HIDDEN
            and len(net['conns']) + 2 <= MAX_CONNS):
        on = [i for i, c in enumerate(net['conns']) if c[3]]
        if on:
            net = add_node(net, on[int(rng.integers(len(on)))])
    return net


def check_net(net) -> None:
    if not isinstance(net, dict) or set(net) != {'nodes', 'conns'}:
        raise ValueError('neuro: net must be {"nodes": [...], "conns": [...]}')
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)  # noqa: E731
    ids = set()
    out = False
    for n in net['nodes']:
        if not (isinstance(n, list) and len(n) == 3 and isinstance(n[0], int) and num(n[1]) and num(n[2])):
            raise ValueError(f'neuro: node {n!r} is not [id, depth, bias]')
        nid, depth, bias = n
        if nid in ids:
            raise ValueError(f'neuro: node {nid} appears twice')
        ids.add(nid)
        if nid == OUTPUT:
            if depth != 1.0:
                raise ValueError(f'neuro: the output node has depth {depth}, not 1')
            out = True
        elif nid < OUTPUT or not 0.0 < depth < 1.0:
            raise ValueError(f'neuro: hidden node {nid} needs an id above {OUTPUT} and 0 < depth < 1')
        if abs(bias) > MAX_WEIGHT:
            raise ValueError(f'neuro: node {nid} bias {bias} is out of bounds')
    if not out:
        raise ValueError('neuro: the network has no output node')
    if len(ids) - 1 > MAX_HIDDEN:
        raise ValueError(f'neuro: {len(ids) - 1} hidden nodes, at most {MAX_HIDDEN}')
    if len(net['conns']) > MAX_CONNS:
        raise ValueError(f'neuro: {len(net["conns"])} links, at most {MAX_CONNS}')
    depth = _depths(net)
    seen = set()
    for c in net['conns']:
        if not (isinstance(c, list) and len(c) == 4 and isinstance(c[0], int) and isinstance(c[1], int)
                and num(c[2]) and isinstance(c[3], bool)):
            raise ValueError(f'neuro: link {c!r} is not [src, dst, weight, on]')
        src, dst, w, _ = c
        if src not in depth or dst not in depth or src == OUTPUT or dst < K:
            raise ValueError(f'neuro: link {src}->{dst} names a node that cannot be its end')
        if not depth[src] < depth[dst]:
            raise ValueError(f'neuro: link {src}->{dst} runs backwards (the network must be feed-forward)')
        if (src, dst) in seen:
            raise ValueError(f'neuro: link {src}->{dst} appears twice')
        seen.add((src, dst))
        if abs(w) > MAX_WEIGHT:
            raise ValueError(f'neuro: link {src}->{dst} weight {w} is out of bounds')


# ----------------------------------------------------------------------------- the family

class Neuro(PerpMethod):
    family = 'neuro'
    space = dict(interval=Choice(('1h', '4h')), entry=Float(0.05, 0.95), exit=Float(-0.5, 0.9),
                 vol_lookback=Int(24, 240), vol_target=Float(0.1, 1.0), max_lev=Float(0.25, 3.0),
                 direction=Choice(('both', 'long')))

    def repair(self, params):
        if params['exit'] > params['entry']:
            params = dict(params, exit=params['entry'])
        return params

    def _scalars(self, params):
        return {k: v for k, v in params.items() if k != 'net'}

    def sample(self, rng):
        p = super().sample(rng)
        k = int(rng.integers(1, 4))
        inputs = sorted(int(i) for i in rng.choice(K, size=k, replace=False))
        net = dict(nodes=[[OUTPUT, 1.0, 0.0]], conns=[[i, OUTPUT, _weight(rng), True] for i in inputs])
        return dict(p, net=net)

    def mutate(self, params, rng, strength=1.0):
        p = super().mutate(self._scalars(params), rng, strength)
        return dict(p, net=mutate_net(params['net'], rng, strength))

    def check(self, params):
        if 'net' not in params:
            raise ValueError('neuro: parameters have no net')
        super().check(self._scalars(params))
        check_net(params['net'])

    def size(self, params):
        """Hidden nodes plus links switched on: what `[lab] complexity_cost` charges per unit."""
        return sum(complexity(params))

    def warmup(self, params):
        return max(WARMUP, params['vol_lookback'] + 1)

    def decider(self, params, bars, bar_ms):
        s = forward(params['net'], features(bars))
        vol = S.realised_vol(bars[:, 4], params['vol_lookback'], bar_ms)
        entry, exit_, both = params['entry'], params['exit'], params['direction'] == 'both'
        target, lev = params['vol_target'], params['max_lev']

        def decide(i, side, held):
            si = s[i]
            if not np.isfinite(si):
                return None
            want = 1 if si > entry else -1 if (both and si < -entry) else 0
            if side == 0:
                return (want, S.vol_size(vol[i], target, lev)) if want else None
            if (side > 0 and si < exit_) or (side < 0 and si > -exit_):
                return (want, S.vol_size(vol[i], target, lev)) if want == -side else (0, 0.0)
            return None
        return decide
