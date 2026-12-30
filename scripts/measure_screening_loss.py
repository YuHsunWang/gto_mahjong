"""Keep selection, exhaustive nomination and gap confirmation independent (#144)."""

import argparse
from dataclasses import replace
from hashlib import sha256
import json
from itertools import combinations
from math import inf, isfinite
from pathlib import Path
from statistics import NormalDist
from time import perf_counter

from taimahjong.analysis import CalibrationProvider
from taimahjong.ev import DEFAULT_RULES, ev_rank
from taimahjong.ev_benchmark import benchmark_corpus
from taimahjong.moments import ClusteredSampleMoments
from taimahjong.tiles import parse_tiles

ROOT = Path(__file__).resolve().parents[1]
CALIBRATION = "sha256:cbf317b58534f75f9c751e65f7197c6dc9c69e2c44694c03052a4247817339da"
ENGINE = "6f710673aa7d30f9a444e7ba89a00077c5e74507c0633ccc712a1385bb382798"
MARGIN = 0.10
HELD_OUT = (
    "123456m34567p234789s",
    "23456789m234p34566s1z",
    "11234m456p678s112233z",
    "11223344556678899p",
    "123789m22456p34567s5z",
    "345678m67889p123s777z",
)
SCOPE = (
    "Model-only estimates. Exhaustive nominations are noisy. "
    "PR #177 (#143) checks four-seat payments on five small walls only "
    "(draw, deal-in, double ron, dealer self-draw, self-draw against a dealer streak). "
    "It does not validate calibrated production rollouts or human outcomes."
)


def cases(mode):
    base = benchmark_corpus()
    if mode == "held-out":
        return tuple(replace(c, name="held-" + c.name, hand=parse_tiles(hand))
                     for c, hand in zip(base, HELD_OUT, strict=True))
    return base[:1] if mode == "smoke" else base


def plan(mode, i):
    if mode == "timing":
        return {"timing": (24, 144000 + i)}
    smoke = mode == "smoke"
    seed = 145000 if smoke else 146000 + i + (6 if mode == "held-out" else 0)
    return {
        "selection": (4 if smoke else 400, seed),
        "reference": (4 if smoke else 1600, seed + 100),
        "confirmation": (4 if smoke else 1600, seed + 200),
    }


def nominate(selection, reference):
    kept = set(selection)
    best = next(iter(reference))
    survivor = next(t for t in reference if t in kept)
    chosen = next(iter(selection))
    near = [t for t in reference if reference[best] - reference[t] <= MARGIN]

    def retention(tiles):
        hits = len(kept.intersection(tiles))
        return {"tiles": tiles, "hits": hits, "rate": hits / len(tiles)}

    return {
        "top": {str(k): retention(list(reference)[:k]) for k in (1, 3, 5)},
        "near": retention(near),
        "pairs": {"screen": [best, survivor], "rank": [survivor, chosen],
                  "total": [best, chosen]},
    }


def paired(a, b):
    if not a.trial_strata or a.trial_strata != b.trial_strata:
        raise ValueError("confirmation needs aligned hidden worlds")
    return ClusteredSampleMoments.from_clustered_values(
        (x - y for x, y in zip(a.trial_values, b.trial_values, strict=True)),
        a.trial_strata,
    )


def gap(a, b):
    moments = paired(a, b)
    interval = moments.ci95
    status = "unresolved"
    if a.discard == b.discard:
        status = "same tile"
    elif interval and moments.standard_error:
        lo, hi = interval
        if lo > MARGIN:
            status = "material"
        elif hi < -MARGIN:
            status = "reversed"
        elif -MARGIN < lo and hi < MARGIN:
            status = "small"
    return dict(mean=moments.mean, ci95=interval, clusters=moments.cluster_count,
                status=status)


def loss_bounds(push, selection):
    """A noisy nomination can miss a better tile even when both picks agree."""
    n = len(push)
    z = NormalDist().inv_cdf(1 - 0.05 / (n * (n - 1))) if n > 1 else 0
    bounds = {(t, t): (0.0, 0.0) for t in push}
    for a, b in combinations(push, 2):
        m = paired(push[a], push[b])
        radius = z * m.standard_error if m.standard_error else inf
        bounds[a, b] = (m.mean - radius, m.mean + radius)
        bounds[b, a] = (-m.mean - radius, -m.mean + radius)

    def compare(left, right):
        # max EV(left) - max EV(right) = max_a min_b (EV(a) - EV(b)).
        lo, hi = (max(min(bounds[a, b][i] for b in right) for a in left)
                  for i in (0, 1))
        status = "material" if lo > MARGIN else "small" if hi < MARGIN else "unresolved"
        return dict(low=max(0.0, lo), high=hi if isfinite(hi) else None, status=status)

    pick = [next(iter(selection))]
    return dict(screen=compare(push, selection), rank=compare(selection, pick),
                total=compare(push, pick))


def evaluate(case, model, phase, sims, seed, record):
    start = perf_counter()
    rows = ev_rank(
        case.hand, case.opponents, case.visible, turns=case.turns,
        scheme=case.scheme, rules=DEFAULT_RULES, calibration=model.calibration,
        opponent_shanten=model.opponent_shanten, sims=sims, seed=seed,
        exhaustive=phase != "selection",
    )
    elapsed = perf_counter() - start
    push = {r.discard: r for r in rows if not r.is_fold}
    if phase != "selection" and set(push) != {i for i, n in enumerate(case.hand) if n}:
        raise ValueError("incomplete exhaustive evaluation")
    # Ordered pairs preserve ranking and integer tile IDs through JSON resume.
    record[phase] = dict(seed=seed, sims=sims, seconds=elapsed,
                         scores=[[t, r.net_ev] for t, r in push.items()])
    if phase == "reference":
        record.update(nominate(dict(record["selection"]["scores"]),
                               dict(record["reference"]["scores"])))
    if phase == "confirmation":
        record["loss"] = {key: gap(push[a], push[b])
                          for key, (a, b) in record["pairs"].items()}
        record["bounds"] = loss_bounds(push, dict(record["selection"]["scores"]))
        record["unresolved"] = [k for k, v in record["bounds"].items()
                                if v["status"] == "unresolved"]


def report(data):
    lines = ["# Screening loss — " + data["mode"], "", SCOPE, "",
             "See docs/screening-loss.md for the frozen protocol.",
             "Calibration " + CALIBRATION, ""]
    for name, r in data["cases"].items():
        lines.append(f"## {name}")
        for phase in ("timing", "selection", "reference", "confirmation"):
            if phase in r:
                p = r[phase]
                lines.append(f"- {phase} {p['sims']} trials, seed {p['seed']}, "
                             f"{p['seconds']:.3f}s, {len(p['scores'])} push tiles")
        if "loss" in r:
            for k, v in {**r["top"], "near": r["near"]}.items():
                label = "near" if k == "near" else "top " + k
                lines.append(f"- {label} retained {v['hits']}/{len(v['tiles'])}")
            for key, v in r["loss"].items():
                a, b = r["pairs"][key]
                ci = v["ci95"]
                bounds = f"[{ci[0]:.4f}, {ci[1]:.4f}]" if ci else "unavailable"
                lines.append(f"- {key} nominated pair ({a} − {b}) {v['mean']:.4f}, "
                             f"95% CI {bounds}, {v['status']}")
            for key, v in r["bounds"].items():
                high = "unbounded" if v["high"] is None else f"{v['high']:.4f}"
                lines.append(f"- {key} loss bounds [{v['low']:.4f}, {high}], {v['status']}")
        lines.append("")
    return "\n".join(lines)


def frozen_model():
    model = CalibrationProvider(ROOT / "data/calibration.json").load()
    engine = sha256(b"".join(p.read_bytes() for p in sorted(
        (ROOT / "taimahjong").rglob("*.py")))).hexdigest()
    if engine != ENGINE or model.calibration_id != CALIBRATION:
        raise SystemExit("engine or calibration differs from frozen protocol")
    return model


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("timing", "smoke", "development", "held-out"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    model = frozen_model()
    args.directory.mkdir(parents=True, exist_ok=True)
    path = args.directory / (args.mode + ".json")
    header = dict(mode=args.mode, engine=ENGINE, calibration=CALIBRATION,
                  script=sha256(Path(__file__).read_bytes()).hexdigest(),
                  margin=MARGIN, scope=SCOPE)
    data = json.loads(path.read_text()) if path.exists() else dict(header, cases={})
    if any(data.get(k) != v for k, v in header.items()):
        raise SystemExit("incompatible checkpoint")
    for i, case in enumerate(cases(args.mode)):
        record = data["cases"].setdefault(case.name, {})
        for phase, (sims, seed) in plan(args.mode, i).items():
            if phase in record:
                continue
            evaluate(case, model, phase, sims, seed, record)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, allow_nan=False))
            tmp.replace(path)
            print(case.name, phase, f"{record[phase]['seconds']:.3f}s", flush=True)
    summary = report(data)
    path.with_suffix(".md").write_text(summary)
    print(summary)


if __name__ == "__main__":
    main()
