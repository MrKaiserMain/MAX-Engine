"""Causal fixed-slot dynamic residency experiment; no runtime modifications.
Cold payload + explicit promotion copies is a conservative proxy, not PCIe time.
Each layer starts from the same resident profile; replay never reads future IDs.
"""
from __future__ import annotations

import argparse
from array import array
import itertools
import json
from pathlib import Path
import random
import sys

# Reuse the repository's validated trace and model-layout readers.
LAB = Path(__file__).resolve().parents[1] / 'max-ultra' / 'engine_lab'
if LAB.is_dir():
    sys.path.insert(0, str(LAB))
from cache_planner import Trace, QWEN, check_order, read_profile, read_trace, sha, profile_bytes
from pack_layout import MAX_BLOB, inspect_pack

VERSION = 'max-adaptive-residency-1'
GUARDED_VERSION = 'max-adaptive-residency-guard-1'
REGRET_DIVISOR = 100
POLICIES = ('static', 'count', 'byte')
WINDOWS = (8, 32, 128)
SWAPS = (1, 2)


def admission(score, sizes, resident, observed, credit, limit, mode):
    """Plan disjoint pairs, with a conservative one-copy break-even margin.

    Score is a decayed count; half its steady-state value estimates the
    next window if the access distribution stays constant.
    Count policy ignores sizes for ranking; byte policy values cold payload.
    Both require available copy credit and cannot swap an unobserved expert in.
    """
    if not credit or not resident or mode == 'static':
        return []
    value = score if mode == 'count' else [n*b for n, b in zip(score, sizes)]
    incoming = sorted((e for e in observed if e not in resident),
                      key=lambda e: (-value[e], e))
    victims = sorted(resident, key=lambda e: (value[e], e))
    pairs = []
    for e in incoming:
        if len(pairs) == limit or len(pairs) == len(victims):
            break
        v = victims[len(pairs)]
        cost = sizes[e]
        # Every promotion is charged even if its demand already occurred.
        margin = 2 if mode == 'count' else 2*cost
        if value[e] - value[v] <= margin:
            if mode == 'count':
                break
            continue
        if cost > credit:
            continue
        pairs.append((e, v))
        credit -= cost
    return pairs


def validate(trace, sizes, initial):
    L, E, K = trace.layers, trace.experts, trace.topk
    if not (1 <= L <= 64 and 1 <= K <= min(E, 32) and 1 <= E <= 512):
        raise ValueError('unsupported geometry')
    if len(trace.data) != L or len({len(a) for a in trace.data}) != 1 or any(
            not a or len(a) % K for a in trace.data):
        raise ValueError('incomplete trace coverage')
    if len(sizes) != L or any(len(a) != E or any(type(b) is not int or not 1 <= b <= MAX_BLOB
                                                for b in a) for a in sizes):
        raise ValueError('invalid payload sizes')
    if len(initial) != L or any(any(type(e) is not int or not 0 <= e < E for e in a)
                                for a in initial):
        raise ValueError('invalid resident sets')


def replay(trace, sizes, initial, mode='static', window=32, max_swaps=1, skip=0, guarded=False):
    validate(trace, sizes, initial)
    if (mode not in POLICIES or window not in WINDOWS or max_swaps not in SWAPS
            or type(guarded) is not bool or type(skip) is not int or not 0 <= skip < len(trace.data[0])//trace.topk):
        raise ValueError('invalid replay parameters')
    totals = dict(rows=0, baseline_cold_bytes=0, cold_bytes=0,
                  promotion_bytes=0, promotions=0, misses=0)
    if guarded:
        totals.update(restoration_bytes=0, restoration_rounds=0)
    per = []
    for l in range(trace.layers):
        sz = sizes[l]
        fixed = set(initial[l]); resident = fixed.copy()
        score = [0]*trace.experts; counts = [0]*trace.experts
        observed = set(); rows = baseline = cold = copies = swaps = misses = peak = 0
        reserve = restored = restores = worst_excess_ppm = 0
        previous_counts = None
        for row in itertools.islice(trace.rows(l), skip, None):
            if len(set(row)) != trace.topk or any(not 0 <= e < trace.experts for e in row):
                raise ValueError('invalid route row')
            # Charge the entire current row against placement BEFORE updating it.
            for e in row:
                if e not in fixed:
                    baseline += sz[e]
                if e not in resident:
                    cold += sz[e]; misses += 1
                counts[e] += 1; observed.add(e)
            rows += 1
            restored_now = 0
            if guarded:
                allowance = baseline // REGRET_DIVISOR
                excess = cold + copies - baseline
                # Before the previous row we reserved both a full restoration
                # and the worst extra cost of one row (at most reserve, because
                # expert IDs are unique). The budget grows monotonically.
                if excess + reserve > allowance or copies + reserve > baseline//10:
                    raise AssertionError('guarded prefix invariant')
                # Restore now if the next unknown row could exhaust the safety
                # margin. Restoration is charged, not treated as a free reset.
                if reserve and excess + 2*reserve > allowance:
                    swaps += len(fixed - resident)
                    copies += reserve; restored += reserve; restores += 1
                    restored_now = reserve
                    resident = fixed.copy(); reserve = 0
            # No end-of-trace lookahead: decisions even at a final full window
            # are charged, as a real online scheduler would not know it is last.
            if mode != 'static' and rows % window == 0:
                score = [old//2 + count for old, count in zip(score, counts)]
                credit = max(0, baseline//10 - copies)
                pairs = admission(score, sz, resident, observed, credit, max_swaps, mode)
                charged = 0
                for e, v in pairs:
                    if guarded:
                        # Require evidence from two completed, disjoint windows.
                        # A one-window spike does not justify a placement change.
                        if previous_counts is None:
                            continue
                        benefit = min(counts[e], previous_counts[e])*sz[e] - max(counts[v], previous_counts[v])*sz[v]
                        if benefit <= sz[e] + sz[v]:
                            continue
                        # Candidate replacements must fund their own payload,
                        # a full rollback, and one worst-case future row.
                        new_reserve = reserve + (sz[v] if v in fixed else 0) - (sz[e] if e in fixed else 0)
                        projected = copies + charged + sz[e]
                        if (cold + projected - baseline + 2*new_reserve > allowance
                                or projected + new_reserve > baseline//10):
                            continue
                        reserve = new_reserve
                    resident.remove(v); resident.add(e); charged += sz[e]
                    swaps += 1
                copies += charged; peak = max(peak, restored_now + charged)
                if copies > baseline//10 or len(resident) != len(fixed):
                    raise AssertionError('copy budget or capacity invariant')
                if guarded:
                    previous_counts = counts
                counts = [0]*trace.experts; observed.clear()
            if guarded:
                peak = max(peak, restored_now)
                if cold + copies - baseline + 2*reserve > baseline//REGRET_DIVISOR or copies + reserve > baseline//10:
                    raise AssertionError('guarded next-row invariant')
                if baseline:
                    worst_excess_ppm = max(worst_excess_ppm, 1000000*(cold+copies-baseline)//baseline)
        item = dict(rows=rows, baseline_cold_bytes=baseline, cold_bytes=cold,
                    promotion_bytes=copies, promotions=swaps, misses=misses)
        if guarded:
            item.update(restoration_bytes=restored, restoration_rounds=restores)
        for k, v in item.items():
            totals[k] += v
        per.append(dict(layer=l, slots=len(fixed), **item, peak_round_copy_bytes=peak))
        if guarded:
            per[-1].update(reserved_restore_bytes=reserve, worst_prefix_excess_ppm=worst_excess_ppm)
    total = totals['cold_bytes'] + totals['promotion_bytes']
    base = totals['baseline_cold_bytes']
    return dict(**totals, total_payload_proxy=total, layers=per,
                reduction=(base-total)/base if base else 0.0,
                copy_fraction=totals['promotion_bytes']/base if base else 0.0)


def gate(result):
    # Use integer inequalities so boundary decisions are deterministic.
    b = result['baseline_cold_bytes']; t = result['total_payload_proxy']
    return b > 0 and 100*t <= 95*b and 10*result['promotion_bytes'] <= b


def analyze(train, holdouts, order, slots, sizes, guarded=False):
    L, E, K = train.layers, train.experts, train.topk
    check_order(order, L, E)
    if type(slots) is not int or not 0 < slots < L*E or not 2 <= len(holdouts) <= 4:
        raise ValueError('need partial cache and two to four holdouts')
    initial = [set() for _ in range(L)]
    for l, e in order[:slots]:
        initial[l].add(e)
    traces = [train, *holdouts]
    for t in traces:
        if (t.layers, t.experts, t.topk) != (L, E, K):
            raise ValueError('trace geometry mismatch')
        validate(t, sizes, initial)
        if len(t.data[0])//K < 512 or not t.sha256:
            raise ValueError('need 512+ records per layer and trace identity')
    if len({t.sha256 for t in traces}) != len(traces) or len({t.routing_sha256 for t in traces}) != len(traces):
        raise ValueError('duplicate trace')
    # Select only on a training file. Holdouts are never used to reselect.
    configs = [('static', 32, 1)] + list(itertools.product(POLICIES[1:], WINDOWS, SWAPS))
    trials = []
    for mode, w, n in configs:
        r = replay(train, sizes, initial, mode, w, n, guarded=guarded)
        trials.append(dict(mode=mode, window=w, max_swaps=n, **{k:v for k,v in r.items() if k != 'layers'}, passed=gate(r)))
    feasible = [r for r in trials if r['passed']]
    chosen = min(feasible, key=lambda r:(r['total_payload_proxy'], r['promotion_bytes'], r['max_swaps'])) if feasible else trials[0]
    held = []
    for t in holdouts:
        r = replay(t, sizes, initial, chosen['mode'], chosen['window'], chosen['max_swaps'], guarded=guarded)
        r.update(trace_sha256=t.sha256, passed=gate(r))
        held.append(r)
    return dict(protocol=GUARDED_VERSION if guarded else VERSION, guarded=guarded, geometry=[L,E,K], slots=slots,
                fixed_slot_capacity_bytes=sum(len(a)*max(s) for a,s in zip(initial,sizes)),
                training_sha256=train.sha256, selection=chosen, training=trials, holdouts=held,
                proxy_gate_pass=chosen['mode'] != 'static' and all(r['passed'] for r in held),
                hardware_validated=False, engine_modified=False,
                note='Per-layer fixed largest-slot capacity and independent causal rounds. Cold payload plus explicit copies is NOT physical I/O, latency or throughput; no active runtime policy is exported.')


def demo(guarded=False):
    """Reproducible artificial stress suite, deliberately not Qwen routing."""
    L, E, K = QWEN
    order = [(l,e) for e in range(E) for l in range(L)]
    sizes = [[random.Random(120*l+e).choice([393216,524288,786432,1048576])
              for e in range(E)] for l in range(L)]
    def build(seed, mode):
        rng = random.Random(seed); out = []
        for _ in range(L):
            a = array('H')
            for _ in range(512):
                if mode == 'stable':
                    pool = range(32,56) if rng.random() < .98 else range(E)
                elif mode == 'shift':
                    pool = range(16)
                else:
                    pool = range(E)
                a.extend(rng.sample(pool,K))
            out.append(a)
        t = Trace(L,E,K,out)
        t.sha256 = t.routing_sha256
        return t
    report = analyze(build(1,'stable'), [build(2,'stable'), build(3,'stable'),
                     build(4,'uniform'), build(5,'shift')], order, 640, sizes, guarded=guarded)
    report.update(source='SYNTHETIC — not Qwen routing',
                  scenarios=['stable A','stable B','uniform','already resident'])
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--demo', action='store_true')
    p.add_argument('--guarded', action='store_true', help='Bound simulated prefix excess to 1%; reserve rollback costs')
    p.add_argument('--train', type=Path)
    p.add_argument('--holdout', type=Path, action='append', default=[])
    p.add_argument('--profile', type=Path)
    p.add_argument('--pack', type=Path)
    p.add_argument('--slots', type=int)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(argv)
    try:
        fields = (a.train, a.profile, a.pack, a.slots)
        if a.demo:
            if any(x is not None for x in fields) or a.holdout:
                raise ValueError('demo cannot be mixed with real trace inputs')
            report = demo(guarded=a.guarded)
        else:
            if any(x is None for x in fields) or not 2 <= len(a.holdout) <= 4:
                raise ValueError('provide pack, profile, slots, training and two to four independent holdouts')
            layout, meta = inspect_pack(a.pack, *QWEN[:2])
            order = read_profile(a.profile, *QWEN[:2])
            report = analyze(read_trace(a.train), [read_trace(t) for t in a.holdout], order, a.slots, layout.sizes, guarded=a.guarded)
            report.update(pack=meta, normalized_profile_sha256=sha(profile_bytes(order,*QWEN[:2])),
                          source='USER-SUPPLIED traces; model identity not encoded in routing dump')
        with a.out.open('x', encoding='utf-8') as f:
            json.dump(report, f, indent=2, allow_nan=False); f.write('\n')
        print('Proxy gate:', report['proxy_gate_pass'], '| GPU validated: False')
        return 0
    except (OSError, ValueError, TypeError, KeyError) as e:
        print('REJECTED:', e, file=sys.stderr); return 1


if __name__ == '__main__':
    raise SystemExit(main())
