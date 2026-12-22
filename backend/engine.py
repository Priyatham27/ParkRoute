from .domain import *
from .routing_provider import SyntheticRoutingProvider
path = SyntheticRoutingProvider.path
dist = SyntheticRoutingProvider.distance
from itertools import combinations, permutations
from time import perf_counter
from statistics import mean
import numpy as np


def slot(rows, b, t, d):
    choices = []
    for lane in range(b.capacity):
        s = t
        for a, z in sorted(
            (x["start"], x["end"])
            for x in rows
            if x["bay"] == b.id and x["lane"] == lane
        ):
            if s + d <= a:
                break
            if s < z:
                s = z
        choices.append((s, lane))
    return min(choices)


def gap(rows):
    groups = {}
    for x in rows:
        groups.setdefault(x["carrier"], []).append(x["wait"])
    means = list(map(mean, groups.values())) or [0]
    return max(means) - min(means)


def metrics(rows, c):
    w = [x["wait"] for x in rows] or [0]
    m = {
        k: sum(x[k] for x in rows)
        for k in [
            "drive",
            "parking",
            "wait",
            "walking",
            "service",
            "delay",
            "drive_m",
            "walk_m",
            "late",
            "lateness",
        ]
    }
    m.update(
        total=sum(x["end"] - x["depart"] for x in rows),
        finish=max([x["end"] for x in rows] or [0]),
        events=len(rows),
        mean=mean(w),
        p90=float(np.percentile(w, 90)),
        gap=gap(rows),
        conflicts=sum(t > 0 for t in w),
        served=sum(len(x["ids"]) for x in rows),
    )
    m["objective"] = m["total"] + c.fairness * m["gap"] + c.lateness * m["lateness"]
    return m


def candidates(ds, bays, c, method):
    out = []
    for b in bays:
        if b.closed:
            continue
        near = sorted(
            [
                d
                for d in ds
                if d.accessible
                and (method < 3 or not d.requested_bay or d.requested_bay == b.id)
                and 2 * dist(b.node, d.node) <= c.meters
            ],
            key=lambda d: dist(b.node, d.node),
        )
        for size in range(1, 2 if method == 1 else min(c.packages, 4, len(near)) + 1):
            for g in combinations(near if size == 1 else near[: c.nearby], size):
                if (
                    sum(d.weight for d in g) > c.kg
                    or sum(d.count for d in g) > c.packages
                ):
                    continue

                def length(p):
                    nodes = [b.node] + [d.node for d in p] + [b.node]
                    return sum(dist(a, z) for a, z in zip(nodes, nodes[1:]))

                tour = min(permutations(g), key=length)
                if length(tour) <= c.meters:
                    out.append((b, tour))
    return out


def visit(c, v, origin, t, opt, rows, method, hold=0, actual=False, prefix=None):
    b, g = opt
    route = path(origin, b.node, True)
    drive = round((len(route) - 1) * 8 * c.traffic)
    delay = hold
    resume = t
    prior_wait = 0
    offset = 0
    if prefix:
        prior_wait = prefix["wait"]
        offset = len(prefix["route"]) - 1
        resume += prefix["drive"] + prefix["delay"] + prior_wait
        route = prefix["route"] + route[1:]
        drive += prefix["drive"]
        delay += prefix["delay"]
    arrival = t + drive + delay + prior_wait
    risk = 1 - b.probability * c.availability
    extra = (
        (int(Random(f"{c.seed}-{v.id}-{g[0].id}").random() < risk) if actual else risk)
        * c.recovery
        if method < 3
        else 0
    )
    parking = round(b.search * c.parking + extra)
    foot = [b.node]
    parts = []
    elapsed = parking
    for d in (*g, b):
        segment = path(foot[-1], d.node)
        foot += segment[1:]
        duration = round((len(segment) - 1) * 144 / c.speed)
        parts.append(
            dict(
                kind="Returning" if d == b else "Walking",
                at=elapsed,
                seconds=duration,
                path=segment,
            )
        )
        elapsed += duration
        if d != b:
            parts.append(
                dict(
                    kind="Delivering",
                    at=elapsed,
                    seconds=d.service,
                    id=d.id,
                    path=[d.node],
                )
            )
            elapsed += d.service
    earliest = max(
        [arrival]
        + ([d.requested_start for d in g] if method >= 3 else [])
        + [d.earliest - p["at"] for d, p in zip(g, parts[1::2])]
    )
    start, lane = slot(rows, b, earliest, elapsed)
    done = {p["id"]: start + p["at"] + p["seconds"] for p in parts if "id" in p}
    late = [max(0, done[d.id] - d.deadline) for d in g]
    service = sum(d.service for d in g)
    return dict(
        vehicle=v.id,
        carrier=v.carrier,
        bay=b.id,
        lane=lane,
        ids=list(done),
        depart=t,
        drive=drive,
        delay=delay,
        arrival=arrival,
        start=start,
        end=start + elapsed,
        wait=start - arrival + prior_wait,
        prior_wait=prior_wait,
        hold=hold,
        resume=resume,
        offset=offset,
        parking=parking,
        walking=elapsed - service - parking,
        service=service,
        route=route,
        foot=foot,
        parts=parts,
        done=done,
        drive_m=40 * (len(route) - 1),
        walk_m=40 * (len(foot) - 1),
        late=sum(x > 0 for x in late),
        lateness=sum(late),
        risk=risk if method < 3 else 0,
        weight=round(sum(d.weight for d in g), 2),
    )


def plan(c, v, ds, bays, method, origin, t):
    opts = candidates(ds, bays, c, method)
    left = {d.id for _, g in opts for d in g}
    if method == 1:
        closest = {
            i: min(
                (o for o in opts if o[1][0].id == i),
                key=lambda o: dist(o[0].node, o[1][0].node),
            )
            for i in left
        }
        opts = [closest[i] for i in sorted(left)]
    seq = []
    pos = origin
    while left:
        available = [o for o in opts if all(d.id in left for d in o[1])]

        def key(o):
            x = visit(c, v, pos, 0, o, [], method)
            return (
                (x["drive"] if method == 1 else x["end"] / len(o[1])),
                min(d.deadline for d in o[1]),
            )

        o = min(available, key=key)
        seq.append(o)
        left.difference_update(d.id for d in o[1])
        pos = o[0].node

    def cost(order):
        time = t
        pos = origin
        score = 0
        for o in order:
            x = visit(c, v, pos, time, o, [], method)
            score += (
                x["drive"]
                if method == 1
                else x["end"] - time + c.lateness * x["lateness"]
            )
            pos, time = o[0].node, x["end"]
        return score

    best = cost(seq)
    steps = 0
    for i in range(len(seq)):
        for j in range(i + 1, len(seq)):
            trial = seq[:i] + seq[i : j + 1][::-1] + seq[j + 1 :]
            score = cost(trial)
            if score < best:
                seq, best = trial, score
            steps += 1
            if steps >= c.budget:
                return seq, opts
    if method != 1:
        # Compare complete schedules for substitutions, splits and adjacent merges.
        index = {}
        for o in opts:
            index.setdefault(frozenset(d.id for d in o[1]), []).append(o)
        for i in reversed(range(len(seq))):
            ids = frozenset(d.id for d in seq[i][1])
            trials = [seq[:i] + [o] + seq[i + 1 :] for o in index[ids]]
            if i + 1 < len(seq):
                union = ids.union(d.id for d in seq[i + 1][1])
                trials.extend(
                    seq[:i] + [o] + seq[i + 2 :] for o in index.get(union, [])
                )
            if len(ids) > 1:
                trials.append(
                    seq[:i]
                    + [min(index[frozenset([d.id])], key=key) for d in seq[i][1]]
                    + seq[i + 1 :]
                )
            for trial in trials:
                score = cost(trial)
                if score < best:
                    seq, best = trial, score
                steps += 1
                if steps >= c.budget:
                    return seq, opts
    return seq, opts


def progress(x, now):
    elapsed = max(0, now - x["resume"])
    hold = min(x["hold"], elapsed)
    duration = x["arrival"] - x["resume"] - x["hold"]
    travel = min(duration, elapsed - hold)
    k = x["offset"] + (len(x["route"]) - 1 - x["offset"]) * travel // max(1, duration)
    return dict(
        route=x["route"][: k + 1],
        drive=x["drive"] - duration + travel,
        delay=x["delay"] - x["hold"] + hold,
        wait=max(0, now - x["arrival"]) + x["prior_wait"],
        depart=x["depart"],
        remaining=x["hold"] - hold,
    )


def solve(
    c,
    data,
    m,
    old=None,
    now=0,
    delays=None,
    adaptive=False,
    locked=None,
    exclusions=None,
    origins=None,
):
    clock = perf_counter()
    vs, bs, ds = data
    previous = (old or {}).get("rows", [])
    rows = (
        list(locked)
        if locked is not None
        else [x for x in previous if x["start"] < now]
    )
    manifests = {}
    available = {}
    disabled = {v.id for v in vs if v.disabled}
    fixed = (
        [
            x
            for x in previous
            if x["start"] >= now
            and x["vehicle"] not in disabled
            and any(
                b.id == x["bay"] and not b.closed and x["lane"] < b.capacity for b in bs
            )
        ]
        if m == 3
        else []
    )
    served = {i for x in rows for i in x["ids"]}
    jobs = {}
    stranded = {}
    saved = (old or {}).get("stranded", {})
    for v in vs:
        history = [x for x in rows if x["vehicle"] == v.id]
        origin = history[-1]["route"][-1] if history else v.node
        origin = (origins or {}).get(v.id, origin)
        t = history[-1]["end"] if history else 0
        previous_release = (old or {}).get("available", {}).get(v.id, v.ready)
        release = max(previous_release, now, t, v.ready) + (delays or {}).get(v.id, 0)
        available[v.id] = release
        hold = release - max(now, t, v.ready)
        prefix = None
        t0 = max(now, t, v.ready)
        moving = next(
            (
                x
                for x in previous
                if x["vehicle"] == v.id and x["depart"] <= now <= x["start"]
            ),
            None,
        )
        if moving and locked is None:
            t = moving["depart"]
            prefix = progress(moving, now)
            origin = prefix["route"][-1]

        elif v.id in saved and locked is None:
            prefix = saved[v.id].copy()
            origin = prefix["route"][-1]
            t = prefix["depart"]
            prefix["wait"] = now - t - prefix["delay"] - prefix["drive"]
        else:
            t = t0
        # Once dispatched, replanning cannot load new parcels.
        loaded = (old or {}).get("manifests", {}).get(v.id)
        owned = sorted((d for d in ds if d.vehicle == v.id), key=lambda d: -d.priority)
        if loaded is None:
            loaded = []
            load = 0
            for d in owned:
                if load + d.weight <= v.capacity:
                    loaded.append(d.id)
                    load += d.weight
        manifests[v.id] = loaded
        pending = [
            d for d in owned if d.id in loaded and d.id not in served and not v.disabled
        ]
        allowed = [b for b in bs if b.id not in (exclusions or {}).get(v.id, [])]
        seq, opts = plan(c, v, pending, allowed, m, origin, t0 + hold)
        if m == 3 and fixed:
            # Retain future groups in original order while still feasible.
            keep = []
            claimed = set()
            for x in fixed:
                if x["vehicle"] != v.id:
                    continue
                match = next(
                    (
                        o
                        for o in opts
                        if o[0].id == x["bay"] and {d.id for d in o[1]} == set(x["ids"])
                    ),
                    None,
                )
                if match:
                    keep.append(match)
                    claimed.update(x["ids"])
            if keep:
                tail, _ = plan(
                    c,
                    v,
                    [d for d in pending if d.id not in claimed],
                    bs,
                    m,
                    keep[-1][0].node,
                    t0 + hold,
                )
                seq = keep + tail
        if not seq and prefix:
            stranded[v.id] = prefix
        if seq:
            jobs[v.id] = [v, origin, t, seq, opts, hold, prefix]
    while jobs:
        proposals = []
        for vid, (v, pos, t, seq, opts, hold, prefix) in jobs.items():
            choices = []
            for order, o in enumerate(seq if adaptive and m == 4 else seq[:1]):
                ids = {d.id for d in o[1]}
                own = next((x for x in fixed if set(x["ids"]) == ids), None)
                calendar = rows + [
                    x for x in fixed if x is not own and x["vehicle"] != vid
                ]
                for candidate in opts:
                    if {d.id for d in candidate[1]} != ids:
                        continue
                    x = visit(c, v, pos, t, candidate, calendar, m, hold, True, prefix)
                    if (
                        own
                        and x["bay"] == own["bay"]
                        and x["arrival"] <= own["start"]
                        and not any(
                            prior["vehicle"] in disabled
                            and prior["bay"] == own["bay"]
                            and prior["start"] >= now
                            and prior["start"] < own["start"]
                            for prior in previous
                        )
                    ):
                        blocker = dict(own, start=0, end=own["start"])
                        x = visit(
                            c,
                            v,
                            pos,
                            t,
                            candidate,
                            calendar + [blocker],
                            m,
                            hold,
                            True,
                            prefix,
                        )
                    cost = (
                        x["end"]
                        + c.lateness * x["lateness"]
                        + c.fairness * gap(rows + [x])
                    )
                    choices.append((cost, order, candidate, x))
            choices.sort(key=lambda a: a[0])
            selected = (
                choices[0]
                if adaptive and m == 4
                else next(a for a in choices if a[2] == seq[0])
            )
            score, index, o, x = selected
            alt = next(
                (
                    a
                    for a in choices
                    if a[3]["bay"] != x["bay"] and set(a[3]["ids"]) == set(x["ids"])
                ),
                None,
            )
            x.update(
                alternative=alt[3]["bay"] if alt else None,
                difference=round(alt[0] - score, 2) if alt else None,
                reason=(
                    "Lowest updated finish + lateness and wait-gap penalties"
                    if adaptive and m == 4
                    else "Independent sequence • earliest available lane"
                    if m <= 2
                    else "Advance calendar • preferred group and protected slots"
                )
                + f". {len(x['ids'])} delivery stop(s) share one parking event. Lane wait {x['wait']} s.",
            )
            proposals.append((x["arrival"], vid, index, x))
        _, vid, index, x = min(proposals)
        v, pos, t, seq, opts, hold, prefix = jobs[vid]
        seq.pop(index)
        fixed = [a for a in fixed if not set(a["ids"]).intersection(x["ids"])]
        if not (c.strict and x["late"]):
            rows.append(x)
            jobs[vid] = [v, x["route"][-1], x["end"], seq, opts, 0, None]
        if not seq:
            del jobs[vid]
    missing = [d.id for d in ds if not any(d.id in x["ids"] for x in rows)]
    stats = metrics(rows, c)
    stats.update(
        unserved=len(missing),
        utilization=round(
            100
            * sum(x["end"] - x["start"] for x in rows)
            / max(1, stats["finish"] * sum(b.capacity for b in bs)),
            1,
        ),
    )
    return dict(
        manifests=manifests,
        available=available,
        method=m,
        stranded=stranded,
        rows=rows,
        metrics=stats,
        missing=missing,
        ms=round((perf_counter() - clock) * 1000, 2),
    )
