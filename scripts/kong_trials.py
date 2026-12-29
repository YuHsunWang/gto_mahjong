"""Can a kong be compared trial by trial, and how often does that settle it?

The trainer keeps no per-trial values for a kong, so every comparison with one
ends in 差不多.  A kong's value is an average over its replacement tile, and
each tile's best discard is already simulated on the same numbered worlds, so
trial i of the kong is the same weighted average of trial i over the tiles.
Its mean is the value the trainer shows today; nothing new is simulated.

collect: play hands with a simple tile-efficiency player, take each kong the
first time it is offered, and store every trial (two independent seeds).
report: rebuild the kong's trials and apply the trainer's own wording rule.

Run: PYTHONPATH=. python scripts/kong_trials.py collect OUT.jsonl.gz [open concealed added]
     PYTHONPATH=. python scripts/kong_trials.py report OUT.jsonl.gz
"""

from __future__ import annotations

import gzip
import json
import sys
import time
from collections import Counter
from dataclasses import replace
from multiprocessing import Pool
from types import SimpleNamespace

from taimahjong import quiz, trainer
from taimahjong.ev import ev_rank, paired_delta_moments, remaining_draws, robbed_kong_risk
from taimahjong.selfplay import KONG_DEAD_WALL_BACKFILL_TILES, Player, _cached_shanten, _settlement
from taimahjong.ukeire import discard_analysis

SECOND_SEED = 0x5EED  # xor: an independent sample of the same decision


# --- collect -----------------------------------------------------------------

def _plays(seed: int):
    """Every first kong offer of one hand. Odd seeds never call; even ones call
    pon or chi whenever it brings the hand closer."""
    game = trainer.play_trainer(seed, seed % 4)
    item, seen = next(game), set()
    while not isinstance(item, trainer.TrainerOutcome):
        spot = item.position
        if isinstance(item, trainer.TrainerDecision):
            melds = len(spot.own_melds) + len(spot.own_kongs)
            item = game.send(discard_analysis(spot.hand, melds, spot.public_counts)[0].discard)
            continue
        if isinstance(item, trainer.TrainerWinDecision):
            item = game.send(True)
            continue
        if isinstance(item, trainer.TrainerKongDecision):
            for index, option in enumerate(item.options):
                if (option.kind, option.tile) not in seen:
                    seen.add((option.kind, option.tile))
                    yield option.kind, index, item
            item = game.send(None)
            continue
        choice = None
        for index, option in enumerate(item.options):
            if option.kind == "kong":
                if ("open", option.meld[0]) not in seen:
                    seen.add(("open", option.meld[0]))
                    yield "open", index, item
            elif seed % 2 == 0 and choice is None:
                post, melds, _ = trainer._post_call(spot, option)
                if _cached_shanten(post, len(melds) + len(spot.own_kongs)) < spot.shanten:
                    choice = index
        item = game.send(choice)


def _ranked(position, hand, melds, kongs, public, seed, sims, table, opening=None):
    """`trainer._best_discard_ev`, keeping every playable discard's trials."""
    template = trainer._score_template(position, melds, kongs)
    if opening is not None:
        template = replace(template, opening_live_draw=opening)
    ranked = ev_rank(
        hand, [opponent.view() for opponent in position.opponents], public,
        len(melds) + len(kongs), position.draws_remaining, sims, seed, template,
        calibration=table.calibration, top_k=quiz.EV_TOP_K, opponent_shanten=table.opponent_shanten,
        scheme=quiz.DEFAULT_SCHEME,
    )
    return [entry for entry in ranked if not entry.is_fold]


def _replacements(position, hand, melds, kongs, public, seed, sims, table, bloom):
    """`trainer._replacement_draw_ev`, tile by tile: (copies, settled value or
    None, [(discard, trials)], strata)."""
    if position.wall_remaining < KONG_DEAD_WALL_BACKFILL_TILES:
        return []
    wall = position.wall_remaining - KONG_DEAD_WALL_BACKFILL_TILES
    after = replace(position, wall_remaining=wall, draws_remaining=min(
        position.draws_remaining, remaining_draws(hand, wall_remaining=wall)))
    winners = [Player("attack") for _ in range(4)]
    winners[position.seat].melds, winners[position.seat].kongs = list(melds), list(kongs)
    rows = []
    for tile in range(34):
        copies = max(0, 4 - hand[tile] - public[tile])
        if not copies:
            continue
        post = tuple(count + (index == tile) for index, count in enumerate(hand))
        if _cached_shanten(post, len(melds) + len(kongs)) == -1:
            deltas, _ = _settlement(
                "tsumo", position.seat, None, winners, post, tile, position.dealer_streak,
                quiz.DEFAULT_SCHEME, kong_bloom=bloom, wall_remaining=wall if bloom else None)
            rows.append((copies, deltas[position.seat], [], ()))
        else:
            ranked = _ranked(after, post, melds, kongs, public, seed, sims, table, opening=False)
            rows.append((copies, None, [(entry.discard, entry.trial_values) for entry in ranked],
                         ranked[0].trial_strata if ranked else ()))
    return rows


def _measure(job):
    game_seed, kind, tile, second = job
    start = time.time()
    index, item = next((index, item) for found, index, item in _plays(game_seed) if (found, _tile(item, index)) == (kind, tile))
    spot, option = item.position, item.options[index]
    table = quiz._analysis_context().calibration
    args = (quiz.REFINE_SIMS, quiz.DEFAULT_SCHEME, table.calibration, table.opponent_shanten)
    seed = trainer._evaluation_seed(spot) ^ (SECOND_SEED if second else 0)
    row = dict(game=game_seed, kind=kind, tile=tile, second=second, turn=spot.turn, shanten=spot.shanten,
               wall=spot.wall_remaining, robbed=0.0, payment=0.0, others=[])
    if kind == "open":
        passing = trainer._pass_estimate(item, seed, *args)
        row["pass"] = [(None, passing.trial_values)]
        row["strata"] = passing.trial_strata
        hand, public = list(spot.hand), list(spot.public_counts)
        hand[tile] -= 3
        public[tile] += 3
        state = tuple(hand), spot.own_melds, spot.own_kongs + ((tile, False),), tuple(public)
        for other in item.options:
            if other.kind != "kong":
                _, pick = trainer._option_rank(item, other, seed, quiz.EV_SIMS, *args[1:])
                if pick is not None:
                    entry = trainer._refine_call_discard(item, other, pick, seed, *args)
                    row["others"].append((other.kind, entry.trial_values))
    else:
        ranked = _ranked(spot, spot.hand, spot.own_melds, spot.own_kongs, spot.public_counts, seed, args[0], table)
        row["pass"] = [(entry.discard, entry.trial_values) for entry in ranked]
        row["strata"] = ranked[0].trial_strata
        state = trainer._post_kong_state(spot, option)
        if kind == "added":
            row["robbed"], row["payment"] = robbed_kong_risk(
                state[0], tile, [opponent.view() for opponent in spot.opponents], state[3],
                spot.draws_remaining, seed, args[0], spot.dealer_streak, trainer._score_template(spot),
                table.calibration, quiz.DEFAULT_SCHEME, opponent_shanten=table.opponent_shanten)
    row["post_shanten"] = _cached_shanten(state[0], len(state[1]) + len(state[2]))
    row["replacements"] = _replacements(spot, *state, seed, args[0], table, bloom=kind != "open")
    row["seconds"] = time.time() - start
    return row


def _tile(item, index):
    option = item.options[index]
    return option.meld[0] if isinstance(item, trainer.TrainerCallDecision) else option.tile


def collect(path, quotas):
    wanted, jobs, game_seed = Counter(quotas), [], 0
    while +wanted:
        game_seed += 1
        for kind, index, item in _plays(game_seed):
            if wanted[kind] > 0:
                wanted[kind] -= 1
                jobs.append((game_seed, kind, _tile(item, index)))
    print(f"{len(jobs)} kong offers in {game_seed} hands", flush=True)
    jobs = [(*job, second) for second in (False, True) for job in jobs]
    with Pool(12, maxtasksperchild=1) as pool, gzip.open(path, "wt") as out:
        for done, row in enumerate(pool.imap_unordered(_measure, jobs), 1):
            out.write(json.dumps(row) + "\n")
            out.flush()
            print(done, len(jobs), row["game"], row["kind"], round(row["seconds"]), flush=True)


# --- report ------------------------------------------------------------------

def _mean(values):
    return sum(values) / len(values)


def _estimate(trials, strata):
    return SimpleNamespace(net_ev=_mean(trials), trial_values=tuple(trials), trial_strata=tuple(strata))


def _best(options, trials):
    """The best discard's trials, chosen on the trial numbers in ``trials``."""
    return max((values for _, values in options), key=lambda values: _mean([values[i] for i in trials]))


def kong_trials(row, choose=None, use=None):
    """The kong's value in each trial of ``use``, discards chosen on ``choose``."""
    count = len(row["strata"])
    choose, use = choose or range(count), use or range(count)
    total = sum(copies for copies, *_ in row["replacements"])
    values = [0.0] * len(use)
    for copies, settled, options, _ in row["replacements"]:
        picked = None if settled is not None else _best(options, choose) if options else [0.0] * count
        for slot, trial in enumerate(use):
            values[slot] += copies / total * (settled if picked is None else picked[trial])
    return [row["payment"] + (1 - row["robbed"]) * value for value in values]


def compare(row, choose=None, use=None):
    """The trainer's wording for kong minus not calling a kong."""
    use = use or range(len(row["strata"]))
    strata = [row["strata"][trial] for trial in use]
    passing = _best(row["pass"], choose or range(len(row["strata"])))
    gap = paired_delta_moments(_estimate(kong_trials(row, choose, use), strata),
                               _estimate([passing[trial] for trial in use], strata))
    return gap, gap.payload(quiz.EV_EFFECT_SIZE_MIN)["wording"]


def report(path):
    with gzip.open(path, "rt") as lines:
        rows = [json.loads(line) for line in lines]
    for row in rows:
        assert all(not strata or strata == row["strata"] for *_, strata in row["replacements"]), "worlds do not pair"
    first = {(row["game"], row["kind"], row["tile"]): row for row in rows if not row["second"]}
    again = {(row["game"], row["kind"], row["tile"]): row for row in rows if row["second"]}
    print("game kind turn shanten->after | kong-pass se wording | second seed | cross-fit | s")
    table = Counter()
    checks = Counter()
    for key, row in sorted(first.items(), key=lambda item: (item[0][1], item[0][0])):
        gap, wording = compare(row)
        half = len(row["strata"]) // 2
        folds = [compare(row, range(half), range(half, 2 * half))[0].mean, compare(row, range(half, 2 * half), range(half))[0].mean]
        table[row["kind"], wording] += 1
        other = ""
        if key in again:
            second, second_wording = compare(again[key])
            other = f"{second.mean:+.2f} {second_wording}"
            if wording == "clear":
                checks["clear"] += 1
                checks["same sign"] += (second.mean > 0) == (gap.mean > 0)
                checks["clear again"] += second_wording == "clear"
        print(row["game"], row["kind"], row["turn"], f"{row['shanten']}->{row['post_shanten']}",
              f"| {gap.mean:+.2f} {gap.standard_error:.2f} {wording} | {other} | {_mean(folds):+.2f} | {row['seconds']:.0f}")
    for kind in ("open", "concealed", "added"):
        count = {word: table[kind, word] for word in ("clear", "marginal", "uncertain")}
        print(kind, count, f"clear {count['clear'] / max(1, sum(count.values())):.0%}")
    print(dict(checks))


if __name__ == "__main__":
    if sys.argv[1] == "collect":
        amounts = [int(value) for value in sys.argv[3:6]] or [20, 20, 10]
        collect(sys.argv[2], dict(zip(("open", "concealed", "added"), amounts)))
    else:
        report(sys.argv[2])
