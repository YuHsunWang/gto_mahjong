"""The 單手 and 殘局 questions: self-play decisions chosen ahead of time.

A question found on the spot is accepted when its best and worst candidates
differ, which says nothing about the best two; most of those could not be told
apart. ``scripts/build_drill_bank.py`` keeps only decisions whose best discard
stays clearly ahead, and stores where each one happens. Replaying that game
rebuilds the whole table, so the file holds no positions of its own.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import quiz
from .config import DEFAULT_GAME_CONFIG
from .quiz import QuizPosition
from .selfplay import DecisionSnapshot, play_game
from .tiles import format_tiles

BANK_PATH = Path(__file__).resolve().parents[1] / "data" / "drill_bank.json"
MODES = ("quiz", "endgame")


@dataclass(frozen=True)
class DrillQuestion:
    game_seed: int
    index: int  # which discard decision of that game
    hand: str  # what the replay must show; a mismatch means the bank is stale
    tags: tuple[tuple[str, str], ...] = ()  # 殘局 only: scheme id -> attack/defense

    def tag(self, scheme_id: str) -> str | None:
        return dict(self.tags).get(scheme_id)


def game_positions(game_seed: int) -> list[QuizPosition]:
    """Every discard decision of one self-play game, in order.

    The table is always played under the default payouts, so a question shows
    the same tiles whichever scheme it is graded under.
    """
    snapshots: list[DecisionSnapshot] = []
    play_game(game_seed, snapshot_hook=snapshots.append, config=DEFAULT_GAME_CONFIG)
    return [quiz._position_from(snapshot, game_seed) for snapshot in snapshots]


@lru_cache(maxsize=1)
def load() -> dict[str, tuple[DrillQuestion, ...]]:
    raw = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    return {
        mode: tuple(
            DrillQuestion(
                entry["game_seed"], entry["index"], entry["hand"],
                tuple(sorted(entry.get("tags", {}).items())),
            )
            for entry in raw[mode]
        )
        for mode in MODES
    }


def question_number(mode: str, requested: int) -> int:
    """Map any integer onto 1..N, so 換一題 can keep counting past the end."""
    return (requested - 1) % len(load()[mode]) + 1


@lru_cache(maxsize=64)
def question(mode: str, number: int) -> tuple[DrillQuestion, QuizPosition]:
    """Return question ``number`` (from 1) and its replayed table."""
    found = load()[mode][number - 1]
    position = game_positions(found.game_seed)[found.index]
    if format_tiles(position.hand) != found.hand:
        raise RuntimeError(
            f"{mode} question {number} no longer replays to {found.hand}; "
            "rebuild data/drill_bank.json with scripts/build_drill_bank.py"
        )
    return found, position
