"""Choose the 單手 and 殘局 questions offline and write data/drill_bank.json.

A decision is kept only if, under both payout schemes,

1. it passes the mode's teaching filter (the same one as before);
2. whichever tile the player picks, the shown grade has a clear ranking; and
3. a fresh, larger simulation still puts the same discard clearly ahead of
   every other legal discard.

Check 3 uses its own seed. Without it, check 2 would favour lucky draws.

Run it again whenever the evaluator, the self-play policy or the calibration
changes. Finished games are kept in --work, so an interrupted run continues.

    PYTHONPATH=. python scripts/build_drill_bank.py --work <dir>
    PYTHONPATH=. python scripts/build_drill_bank.py --check   # apply 2 and 3 to all stored questions
"""

from __future__ import annotations

import argparse
import json
import random
from multiprocessing import Pool
from pathlib import Path

from taimahjong import drill_bank, endgame, quiz
from taimahjong.analysis import AnalysisContext, CalibrationProvider
from taimahjong.config import GameConfig
from taimahjong.ev import ev_rank, evaluate_discard, paired_delta_moments
from taimahjong.tiles import format_tiles

SCHEMES = ("3-1", "5-2")
CONFIRM_SIMS = 800
CONFIRM_SEED_OFFSET = 7_919_000_003
TRIES_PER_GAME = 2
FIRST_GAME_SEED = 5_000_000
ROOT = Path(__file__).resolve().parents[1]


def _contexts() -> dict[str, AnalysisContext]:
    calibration = CalibrationProvider(ROOT / "data" / "calibration.json").load()
    if calibration.calibration is None:
        raise SystemExit("the bank must be built with the calibration the server uses")
    return {scheme: AnalysisContext(GameConfig.from_id(scheme), calibration) for scheme in SCHEMES}


def _spread(entries) -> float:
    playable = [entry.net_ev for entry in entries if not entry.is_fold]
    return max(playable) - min(playable) if len(playable) > 1 else 0.0


def _every_answer_is_clear(position, context) -> bool:
    return all(
        quiz.grade(position, tile, context.game.scheme, context).ranking_state == "clear"
        for tile, count in enumerate(position.hand) if count
    )


def _confirmed(position, context) -> bool:
    """The answer beats every other legal discard, not only the shown runner-up.

    The shown ranking prices a few survivors, so any tile may turn out best here.
    Those clearly behind at the grading budget are done; the runner-up and the
    rest are settled at CONFIRM_SIMS.
    """
    minimum = quiz.scaled_threshold(quiz.EV_EFFECT_SIZE_MIN, context.game.scheme)
    answer, runner_up = (entry.discard for entry in quiz._rank(position, analysis=context)[:2])
    shared = (
        [opponent.view() for opponent in position.opponents],
        position.public_counts, len(position.own_melds) + len(position.own_kongs),
        position.draws_remaining,
    )
    options = {
        "seed": quiz._evaluation_seed(position) + CONFIRM_SEED_OFFSET,
        "context_template": quiz._score_template(position),
        "calibration": context.calibration.calibration,
        "opponent_shanten": context.calibration.opponent_shanten,
        "scheme": context.game.scheme,
    }

    def behind(best, other) -> bool:
        gap = paired_delta_moments(best, other)
        return gap.crosses_zero is False and gap.mean >= minimum

    def fresh(tile: int):
        return evaluate_discard(position.hand, tile, *shared, sims=CONFIRM_SIMS, **options)

    every = {
        entry.discard: entry
        for entry in ev_rank(position.hand, *shared, sims=quiz.REFINE_SIMS, exhaustive=True, **options)
        if not entry.is_fold
    }
    unsettled = [
        tile for tile, entry in every.items()
        if tile != answer and (tile == runner_up or not behind(every[answer], entry))
    ]
    best = fresh(answer)
    return all(behind(best, fresh(tile)) for tile in unsettled)


def _accept(mode: str, position, contexts) -> dict | None:
    gap_min = quiz.EV_GAP_MIN if mode == "quiz" else endgame.ENDGAME_EV_GAP_MIN
    if any(_spread(quiz._rank_cached(position, context)) < gap_min for context in contexts.values()):
        return None
    tags = {}
    for scheme, context in contexts.items():
        ranked = quiz._full_rank(position, analysis=context)
        playable = [entry for entry in ranked if not entry.is_fold]
        if len(playable) < 2 or _spread(ranked) < gap_min:
            return None
        gap = paired_delta_moments(playable[0], playable[1])
        if gap.crosses_zero or gap.mean < quiz.scaled_threshold(quiz.EV_EFFECT_SIZE_MIN, context.game.scheme):
            return None
        tags[scheme] = endgame._tag(ranked)
    if len({quiz._rank(position, analysis=context)[0].discard for context in contexts.values()}) != 1:
        return None
    for context in contexts.values():
        if not _confirmed(position, context) or not _every_answer_is_clear(position, context):
            return None
    return tags


def _search(job: tuple[int, tuple[str, ...]]) -> dict:
    """At most one question per mode from one game, never the same decision twice."""
    game_seed, modes = job
    contexts = _contexts()
    positions = list(enumerate(drill_bank.game_positions(game_seed)))
    random.Random(game_seed).shuffle(positions)
    found: dict = {"game_seed": game_seed}
    used = None
    for mode in modes:
        wanted = quiz._interesting if mode == "quiz" else endgame._pressure
        fitting = [(index, position) for index, position in positions if index != used and wanted(position)]
        for index, position in fitting[:TRIES_PER_GAME]:
            tags = _accept(mode, position, contexts)
            if tags is None:
                continue
            entry = {"game_seed": game_seed, "index": index, "hand": format_tiles(position.hand)}
            if mode == "endgame":
                entry["tags"] = tags
            found[mode] = entry
            used = index
            break
    return found


def _stored_is_clear(job: tuple[str, int]) -> tuple[str, int, bool]:
    mode, number = job
    question, position = drill_bank.question(mode, number)
    return mode, number, all(
        _every_answer_is_clear(position, context)
        and _confirmed(position, context)
        and (mode != "endgame" or endgame._tag(quiz._full_rank(position, analysis=context)) == question.tag(scheme))
        for scheme, context in _contexts().items()
    )


def _check(processes: int) -> None:
    jobs = [(mode, number) for mode in drill_bank.MODES for number in range(1, len(drill_bank.load()[mode]) + 1)]
    with Pool(processes) as pool:
        bad = [(mode, number) for mode, number, clear in pool.imap_unordered(_stored_is_clear, jobs) if not clear]
    print(f"checked {len(jobs)} questions; no longer accepted: {sorted(bad)}")
    if bad:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--quiz", type=int, default=200)
    parser.add_argument("--endgame", type=int, default=200)
    parser.add_argument("--processes", type=int, default=10)
    args = parser.parse_args()
    if args.check:
        _check(args.processes)
        return
    if args.work is None:
        parser.error("--work is required to build the bank")
    wanted = {"quiz": args.quiz, "endgame": args.endgame}
    args.work.mkdir(parents=True, exist_ok=True)
    log = args.work / "games.jsonl"
    rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def counts() -> dict[str, int]:
        return {mode: sum(mode in row for row in rows) for mode in drill_bank.MODES}

    def missing() -> tuple[str, ...]:
        return tuple(mode for mode, count in counts().items() if count < wanted[mode])

    done = {row["game_seed"] for row in rows}
    batch = args.processes * 4
    next_seed = FIRST_GAME_SEED
    with Pool(args.processes, maxtasksperchild=8) as pool, log.open("a") as out:
        while modes := missing():
            seeds = []
            while len(seeds) < batch:
                if next_seed not in done:
                    seeds.append(next_seed)
                next_seed += 1
            for row in pool.imap_unordered(_search, [(seed, modes) for seed in seeds]):
                rows.append(row)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
            print(len(rows), "games", counts(), flush=True)
    rows.sort(key=lambda row: row["game_seed"])
    bank = {
        mode: [row[mode] for row in rows if mode in row][:wanted[mode]]
        for mode in drill_bank.MODES
    }
    lines = [
        f' "{mode}": [\n  ' + ",\n  ".join(json.dumps(entry) for entry in bank[mode]) + "\n ]"
        for mode in drill_bank.MODES
    ]
    drill_bank.BANK_PATH.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
