"""PYTHONPATH=. python scripts/kong_methods.py explore
Repeat with verify, check, own and finally summary. Resume by offer and method.
For example, PYTHONPATH=. python scripts/kong_methods.py check 0 8
Use optional start stop indices within each split for smaller batches.
KONG_DATA names the folder with the reference offers (kong-ref) and raw results.
"""
import json
import math
import os
import random
import sys
import time
from collections import Counter
from dataclasses import replace
from functools import partial
from pathlib import Path
from statistics import mean, variance

import kong_trials as k
from taimahjong import quiz as q, rollout_parallel as rp, trainer as t
from taimahjong.ukeire import discard_analysis, ukeire

root = Path(os.environ.get(
    "KONG_DATA", Path.home() / "data/results/mahjong-kong-trials/methods-2026-12-29"))
out = root / "codex-kong/results"
try:
    out.mkdir(parents=True, exist_ok=True)
except PermissionError:
    out = Path(".kong-results")
    out.mkdir(exist_ok=True)
refs = [json.loads(line) for line in (root / "kong-ref/precise.jsonl").read_text().splitlines()]
games = sorted({r["game"] for r in refs})
dev = random.Random(71).sample(games, 7)
scheme = q.DEFAULT_SCHEME
run = rp.run_calls
count = 0


def counted(calls, *args, **kwargs):
    """Count terminal jobs before dispatch, including pilot and fold runs."""
    global count
    if calls and isinstance(calls[0], partial) and calls[0].func.__name__ == "resolve_one":
        count += len(calls)
    return run(calls, *args, **kwargs)


def stats(v):
    return mean(v), variance(v) / len(v)


def clock():
    return sum(os.times()[:4]), time.monotonic()


def other(item, seed, args):
    def values(n):
        answers = {"pass": t._pass_estimate(item, seed, n, *args).trial_values}
        for opt, d in picks:
            answers[opt.kind + str(opt.meld)] = t._refine_call_discard(
                item, opt, d, seed, n, *args).trial_values
        return answers

    picks = [(o, t._option_rank(item, o, seed ^ 98765, q.EV_SIMS, *args)[1])
             for o in item.options if o.kind != "kong"]
    answers = values(2000)
    best = max(answers.values(), key=mean)
    return dict(value=stats(best), answers={a: stats(v) for a, v in answers.items()})


def measure(item, opt, seed, args, method, budget=1000):
    s = item.position
    own = opt.kind != "kong"
    if own:
        hand, melds, kongs, public = t._post_kong_state(s, opt)
    else:
        tile = opt.meld[0]
        hand = tuple(c - 3 * (i == tile) for i, c in enumerate(s.hand))
        public = tuple(c + 3 * (i == tile) for i, c in enumerate(s.public_counts))
        melds, kongs = s.own_melds, s.own_kongs + ((tile, False),)
    rows = list(t._replacements(s, hand, melds, kongs, public, scheme, kong_bloom=own))
    total = sum(r[0] for r in rows)
    views = [p.view() for p in s.opponents]
    m = len(melds) + len(kongs)
    tables = dict(scheme=scheme, calibration=args[1], opponent_shanten=args[2])
    base = (k._cached_shanten(hand, m), -sum(ukeire(hand, m, public).values()))
    rng = random.Random(seed ^ 1337)
    allocation = Counter(rng.choices(range(len(rows)), [r[0] for r in rows], k=budget))
    # A and R reuse a numbered world across tiles. B batches independent
    # categorical draws. C/D/E estimate each stratum on a distinct seed.
    exact = method in ("A", "R")
    iid = method == "B"

    def play(i):
        global count
        count = 0
        copies, settled, after, post = rows[i]
        n = 200 if method == "R" else 100
        if not exact:
            n = allocation[i] if iid else max(2, round(budget * copies / total))
        if settled is not None or not n:
            return [settled] * n, 0, 0
        world = views, public, m, after.draws_remaining
        template = replace(t._score_template(after, melds, kongs), opening_live_draw=False)
        simulated = exact or method == "E"
        if not simulated:
            best = discard_analysis(post, m, public)[0]
            simulated = method == "C" and (best.shanten_after, -best.total) < base
            d = best.discard
        if simulated:
            ranked = t.ev_rank(post, *world, 200 if method == "R" else 12,
                               seed ^ t.OPEN_KONG_PICK_SEED, template, top_k=q.EV_TOP_K, **tables)
            d = max((e for e in ranked if not e.is_fold), key=lambda e: e.net_ev).discard
        picks = count
        v = t.evaluate_discard(post, d, *world, n, seed if exact else seed + 10001 + i,
                               template, **tables).trial_values
        assert count == picks + n
        return v, count, picks

    played = run([partial(play, i) for i in range(len(rows))], min_parallel=2)
    weights = [r[0] / total for r in rows]
    vectors, counts, picks = zip(*played)
    if exact:
        v = tuple(sum(r[0] * x for r, x in zip(rows, vs)) / total for vs in zip(*vectors))
        value = stats(v)
    elif iid:
        value = stats([x for vs in vectors for x in vs])
    else:
        value = (sum(w * mean(vs) for w, vs in zip(weights, vectors)),
                 sum(w*w * stats(vs)[1] for w, vs in zip(weights, vectors)))
    return dict(value=value, rolls=sum(counts), picks=sum(picks), kinds=len(rows)), v if exact else None


def experiment(split, jobs):
    global count
    rp.set_workers(8)
    rp.run_calls = counted
    table = q._analysis_context().calibration
    args = scheme, table.calibration, table.opponent_shanten
    path = out / (split + ".jsonl")
    done = {(r["game"], r["tile"], r["method"]) for r in read(path)}
    for game, tile, kind in jobs:
        i, item = next((i, it) for kd, i, it in k._plays(game) if kd == kind and
                       (it.options[i].meld[0] if kd == "open" else it.options[i].tile) == tile)
        opt = item.options[i]
        seed = t._evaluation_seed(item.position) ^ 0x123456
        for method in methods(split):
            if (game, tile, method) in done:
                continue
            count = 0
            cpu, wall = clock()
            if method == "O":
                row = other(item, seed, args)
                row["rolls"] = count
            elif method == "X":
                row = diagnostics(item, opt, seed, args)
            elif method == "P":
                row = own_pass(item, opt, seed, args)
            else:
                row, _ = measure(item, opt, seed, args, method)
            end, now = clock()
            row.update(game=game, tile=tile, kind=kind, method=method, cpu=end-cpu, wall=now-wall)
            with path.open("a") as f:
                print(json.dumps(row), file=f, flush=True)
            print(game, tile, method, row.get("rolls"), round(now-wall, 2), flush=True)


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def diagnostics(item, opt, seed, args):
    # Same trial count matters because the hidden sampler shuffles quantiles.
    _, v = measure(item, opt, seed, args, "A")
    reference = t._open_kong_trials(item, opt, seed, 100, *args)
    assert reference == v
    pairs = {}
    for o in [None] + [o for o in item.options if o.kind == "pon"]:
        if o is None:
            entry = t._pass_estimate(item, seed, 100, *args)
        else:
            d = t._option_rank(item, o, seed ^ 98765, q.EV_SIMS, *args)[1]
            entry = t._refine_call_discard(item, o, d, seed, 100, *args)
        y = entry.trial_values
        pairs["pon" if o else "pass"] = [
            variance(a-b for a, b in zip(v, y)), variance(v) + variance(y)]
    return dict(pairs=pairs, matched=len(v))


def own_pass(item, opt, seed, args):
    s = item.position
    views = [p.view() for p in s.opponents]
    world = views, s.public_counts, len(s.own_melds)+len(s.own_kongs), s.draws_remaining
    tables = dict(calibration=args[1], opponent_shanten=args[2], scheme=scheme)
    template = t._score_template(s)
    ranked = t.ev_rank(s.hand, *world, 200, seed ^ 98765, template, top_k=q.EV_TOP_K, **tables)
    d = max((e for e in ranked if not e.is_fold), key=lambda e: e.net_ev).discard
    entry = t.evaluate_discard(s.hand, d, *world, 2000, seed ^ 76543, template, **tables)
    risk = (0, 0)
    if opt.kind == "added":
        hand, _, _, public = t._post_kong_state(s, opt)
        risk = t.robbed_kong_risk(hand, opt.tile, views, public, s.draws_remaining,
                                  seed ^ 54321, 200, s.dealer_streak, template, **tables)
    return dict(value=stats(entry.trial_values), rolls=count, risk=risk)


def methods(split):
    return {"own": "PRD", "verify": "X"}.get(split, "OABCDE")


def jobs(split):
    if split == "own":
        return [(29, 30, "concealed"), (31, 25, "concealed"),
                (130, 4, "added"), (152, 25, "added")]
    return [(r["game"], r["tile"], "open") for r in refs
            if (r["game"] in dev) == (split != "check")]


def rms(xs):
    return math.sqrt(mean(x*x for x in xs))


def summary(split):
    data = {(r["game"], r["tile"], r["method"]): r for r in read(out / (split+".jsonl"))}
    group = [{m: data[g, tile, m] for m in methods(split)} for g, tile, _ in jobs(split)
             if all((g, tile, m) in data for m in methods(split))]
    print(split, len(group), "/", len(jobs(split)))
    if not group:
        return
    if split == "verify":
        print("exact trials", sum(a["X"]["matched"] for a in group))
        for name in ("pass", "pon"):
            x, y = zip(*(a["X"]["pairs"][name] for a in group if name in a["X"]["pairs"]))
            print(name, "paired/independent variance", mean(x)/mean(y), len(x))
        return
    own = split == "own"
    plain = "P" if own else "O"
    base = "R" if own else "A"
    clear = Counter()
    for a in group:
        o = a[plain]
        if own:
            risk, payment = o["risk"]
            for m in "RD":
                v, var = a[m]["value"]
                a[m]["value"] = payment+(1-risk)*v, (1-risk)**2*var
            target = a["R"]["value"][0]
            gap = target-o["value"][0]
            print(o["kind"], o["game"], "risk/payment", o["risk"], "pass R D",
                  *(round(a[m]["value"][0], 4) for m in "PRD"))
        else:
            ref = next(r for r in refs if (r["game"], r["tile"]) == (o["game"], o["tile"]))
            target = ref["options"]["kong"][0]
            rival, se = max(v for k, v in ref["options"].items() if k != "kong")
            gap = target - rival
            if abs(gap) > t.OPEN_KONG_Z * math.hypot(se, ref["options"]["kong"][1]):
                clear["positive" if gap > 0 else "negative"] += 1
        a.update(target=target, gap=gap)
    def avg(m, key):
        return mean(a[m][key] for a in group)
    if not own:
        print("clear refs positive/negative", clear["positive"], clear["negative"])
    print("base", base, "positive refs", sum(a["gap"]>0 for a in group), "other rolls cpu wall",
          *(round(avg(plain,k),3) for k in ("rolls","cpu","wall")))
    print("method rolls picks cpu wall rmsSE rmse signed settled wrong normalizedRolls CPUx totalCPUx positiveSettled gapRMSE")
    for m in methods(split)[1:]:
        errors, vs = [], []
        settled = wrong = positive = 0
        gap_errors = []
        for a in group:
            x, v = a[m]["value"]
            y, w = a[plain]["value"]
            errors.append(x-a["target"])
            gap_errors.append(x-y-a["gap"])
            vs.append(v)
            if abs(x-y) > t.OPEN_KONG_Z * math.sqrt(v+w):
                settled += 1
                positive += x > y
                wrong += (x-y)*a["gap"] < 0
        # Scale only the valuation stage to the baseline's pooled mean variance.
        factor = mean(vs)/mean(a[base]["value"][1] for a in group)
        picks = avg(m,"picks")
        normalized = picks + (avg(m,"rolls")-picks)*factor
        other_cpu = avg(plain,"cpu")
        print(m, *(round(x,4) for x in (avg(m,"rolls"), picks, avg(m,"cpu"), avg(m,"wall"),
              math.sqrt(mean(vs)), rms(errors), mean(errors), settled, wrong, normalized,
              avg(base,"cpu")/avg(m,"cpu"), (other_cpu+avg(base,"cpu"))/(other_cpu+avg(m,"cpu")),
              positive, rms(gap_errors))))
    if not own:
        print("kinds passSD A_SD B_variance valuation_ratio",
              avg("A","kinds"), math.sqrt(mean(a["O"]["answers"]["pass"][1]*2000 for a in group)),
              math.sqrt(mean(a["A"]["value"][1]*100 for a in group)),
              mean(a["B"]["value"][1]*1000 for a in group),
              mean((a["A"]["rolls"]-a["A"]["picks"])*a["A"]["value"][1] for a in group) /
              mean(a["B"]["value"][1]*1000 for a in group))
        differences = [a["D"]["value"][0]-a["E"]["value"][0] for a in group]
        print("D minus E mean and descriptive SE", mean(differences),
              math.sqrt(stats(differences)[1]) if len(group)>1 else None)
        print("D vs A normalized speed", avg("A", "rolls") /
              (avg("D", "rolls") * mean(a["D"]["value"][1] for a in group)
               / mean(a["A"]["value"][1] for a in group)))


if __name__ == "__main__":
    split = sys.argv[1]
    if split == "summary":
        print("reference budgets from precise.py")
        import ast
        tree = ast.parse((root / "kong-ref/precise.py").read_text())
        for node in tree.body:
            if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "(SCREEN, KONG, PLAIN)":
                print(ast.literal_eval(node.value))
        print("settings", t.OPEN_KONG_Z, q.DEFAULT_SCHEME, "references", len(refs),
              "pick/value/other", t.OPEN_KONG_PICK_SIMS, t.OPEN_KONG_SIMS, t.OPEN_KONG_OTHER_SIMS,
              "call pick", q.EV_SIMS, "own", q.REFINE_SIMS, "workers", 8, "target", 1000)
        print("reference max residual", max(abs(r["mean_check"]) for r in refs))
        for name in ("explore", "check", "verify", "own"):
            summary(name)
    else:
        start, stop = (map(int, sys.argv[2:]) if len(sys.argv)>2 else (0, None))
        experiment(split, jobs(split)[start:stop])
