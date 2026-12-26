"""Measure what the kong and declined-call EV fixes change in the trainer.

``collect`` replays seeded trainer games with a deterministic bot in the human
seat and lists every kong and pon/chi decision.  ``evaluate`` prices listed
decisions with whichever checkout ``--repo`` names, so the code before and
after the fix sees the same positions and the same random seeds.  ``report``
pairs the two.  Losses use a second, independent seed: the seed that picked an
action would flatter it.  Games, not decisions, are the bootstrap unit.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

LOSS_SEED_OFFSET = 0x5EED_0FF5E7


def _decisions(game_seed: int):
    """Yield (index, decision) for one game; every kong and call is declined
    unless the self-play policy would take the pon/chi."""
    from taimahjong.ev import _production_discard_policy
    from taimahjong.selfplay import Player, _best_call
    from taimahjong.trainer import (
        TrainerCallDecision, TrainerDecision, TrainerOutcome, play_trainer,
    )

    game = play_trainer(game_seed, human_seat=game_seed % 4)
    item = next(game)
    index = 0
    while not isinstance(item, TrainerOutcome):
        position = item.position
        if isinstance(item, TrainerDecision):
            unseen = tuple(4 - seen for seen in position.visible_counts)
            item = game.send(_production_discard_policy(
                position.hand, unseen, len(position.own_melds) + len(position.own_kongs),
            ))
            continue
        yield index, item
        index += 1
        choice = None
        if isinstance(item, TrainerCallDecision):
            player = Player(
                "attack", list(position.hand), melds=list(position.own_melds),
                kongs=list(position.own_kongs),
            )
            for kind in ("pon", "chi"):
                if not any(option.kind == kind for option in item.options):
                    continue
                wanted = _best_call(player, item.offered_tile, chi=kind == "chi")
                choice = next((
                    slot for slot, option in enumerate(item.options)
                    if wanted and option.kind == kind
                    and tuple(sorted(option.meld)) == tuple(sorted(wanted[1]))
                ), None)
                if choice is not None:
                    break
        item = game.send(choice)


def _describe(game_seed: int) -> list[dict]:
    rows = []
    for index, decision in _decisions(game_seed):
        position = decision.position
        rows.append({
            "game": game_seed, "index": index,
            "type": "call" if hasattr(decision, "discarder") else "kong",
            "discarder": getattr(decision, "discarder", None),
            "seat": position.seat, "wall": position.wall_remaining,
            "shanten": position.shanten,
            "options": [option.kind for option in decision.options],
            "post_shanten": [
                getattr(option, "post_shanten", None) for option in decision.options
            ],
        })
    return rows


def _evaluate(task: tuple[dict, int]) -> dict:
    from taimahjong import quiz, trainer
    from taimahjong.analysis import CalibrationProvider

    row, sims = task
    decision = next(
        item for index, item in _decisions(row["game"]) if index == row["index"]
    )
    # The library default is the uncalibrated fallback; price as the server does.
    tables = CalibrationProvider(
        Path(trainer.__file__).resolve().parents[1] / "data" / "calibration.json",
    ).load()
    assert not tables.fallback_used
    args = (
        quiz._analysis_context().game.scheme, tables.calibration, tables.opponent_shanten,
    )
    seed = trainer._evaluation_seed(decision.position)
    started = time.perf_counter()
    values = []
    for base in (seed, seed ^ LOSS_SEED_OFFSET):
        if row["type"] == "kong":
            values.append([trainer._kong_pass_ev(decision, base, sims, *args)] + [
                trainer._kong_option_ev(decision, option, base, sims, *args)
                for option in decision.options
            ])
        else:
            priced = [trainer._pass_ev(decision, base, sims, *args)]
            for option in decision.options:
                # As in evaluate_call: a cheap stage picks the post-call discard.
                _, discard = (None, None) if option.kind == "kong" else trainer._option_rank(
                    decision, option, seed, quiz.EV_SIMS, *args,
                )
                priced.append(trainer._refine_option(
                    decision, option, discard, base, sims, *args,
                ))
            values.append(priced)
    return {
        **row, "sims": sims, "seconds": time.perf_counter() - started,
        "select": values[0], "holdout": values[1],
    }


def _bootstrap(rows: list[dict], statistic, rng: random.Random, rounds: int = 4000):
    games: dict[int, list[dict]] = {}
    for row in rows:
        games.setdefault(row["game"], []).append(row)
    clusters = list(games.values())
    draws = sorted(
        statistic([row for cluster in rng.choices(clusters, k=len(clusters)) for row in cluster])
        for _ in range(rounds)
    )
    return draws[int(0.025 * rounds)], draws[int(0.975 * rounds) - 1]


def _report(before: Path, after: Path) -> None:
    def load(path: Path) -> dict:
        rows = map(json.loads, path.read_text().splitlines())
        return {(row["game"], row["index"]): row for row in rows}

    old, new = load(before), load(after)
    groups: dict[str, list[dict]] = {}
    for key in sorted(old.keys() & new.keys()):
        first, second = old[key], new[key]
        assert first["options"] == second["options"] and first["sims"] == second["sims"]
        best = [row["select"].index(max(row["select"])) for row in (first, second)]
        pair = {
            "game": key[0], "flip": float(best[0] != best[1]),
            "loss": second["holdout"][best[1]] - second["holdout"][best[0]],
            "old_acts": float(best[0] > 0), "new_acts": float(best[1] > 0),
        }
        if first["type"] == "kong" or "kong" in first["options"]:
            for slot, kind in enumerate(first["options"], 1):
                if kind in ("concealed", "added", "kong"):
                    tenpai = first["post_shanten"][slot - 1]
                    label = "open" if kind == "kong" else kind
                    entry = {**pair, "shift": second["holdout"][slot] - first["holdout"][slot]}
                    names = [f"kong:{label}:all"]
                    if tenpai is not None:
                        names.append(f"kong:{label}:{'tenpai' if tenpai <= 0 else 'not-tenpai'}")
                    for name in names:
                        groups.setdefault(name, []).append(entry)
        else:
            entry = {**pair, "shift": second["holdout"][0] - first["holdout"][0]}
            groups.setdefault("pass:all", []).append(entry)
            groups.setdefault(f"pass:discarder+{(first['seat'] - first['discarder']) % 4}", []).append(entry)

    rng = random.Random(20261223)
    print("group | n | games | flip rate | mean EV shift | mean loss | old/new acts")
    for name, rows in sorted(groups.items()):
        cells = []
        for field in ("flip", "shift", "loss"):
            def mean(sample, field=field):
                return sum(row[field] for row in sample) / len(sample)
            low, high = _bootstrap(rows, mean, rng)
            cells.append(f"{mean(rows):.3f} [{low:.3f}, {high:.3f}]")
        acts = "/".join(str(int(sum(row[key] for row in rows))) for key in ("old_acts", "new_acts"))
        print(" | ".join([name, str(len(rows)), str(len({row['game'] for row in rows})), *cells, acts]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect")
    collect.add_argument("--games", type=int, required=True)
    collect.add_argument("--seed", type=int, default=1_000_000)
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--decisions", type=Path, required=True)
    evaluate.add_argument("--sims", type=int, default=800)
    for command in (collect, evaluate):
        command.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--workers", type=int, default=1)
    report = commands.add_parser("report")
    report.add_argument("before", type=Path)
    report.add_argument("after", type=Path)
    args = parser.parse_args()
    if args.command == "report":
        _report(args.before, args.after)
        return
    # Fork after the path is set, so every worker prices with the named checkout.
    sys.path.insert(0, str(args.repo.resolve()))
    import taimahjong
    assert Path(taimahjong.__file__).resolve().parents[1] == args.repo.resolve()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(args.workers) as pool:
        if args.command == "collect":
            seeds = range(args.seed, args.seed + args.games)
            with args.output.open("w") as output:
                for rows in pool.map(_describe, seeds, chunksize=20):
                    output.writelines(json.dumps(row) + "\n" for row in rows)
            return
        done = set()
        if args.output.exists():
            done = {
                (row["game"], row["index"])
                for row in map(json.loads, args.output.read_text().splitlines())
            }
        tasks = [
            (row, args.sims) for row in map(json.loads, args.decisions.read_text().splitlines())
            if (row["game"], row["index"]) not in done
        ]
        with args.output.open("a") as output:
            # Written as they finish, so an interrupted run resumes where it stopped.
            for future in as_completed([pool.submit(_evaluate, task) for task in tasks]):
                output.write(json.dumps(future.result()) + "\n")
                output.flush()


if __name__ == "__main__":
    main()
