"""The late-game filter and push/fold tag behind the 殘局 drill questions.

Used by ``scripts/build_drill_bank.py``. Questions are graded by
:func:`taimahjong.quiz.grade`, like every other discard.
"""

from __future__ import annotations

from .ev import EVRankEntry
from .quiz import QuizPosition

# Late-game pressure filter (initial definition per docs/ui-plan.md; tune later).
ENDGAME_WALL_MAX = 20
ENDGAME_SHANTEN_MAX = 1
# Stricter than quiz.EV_GAP_MIN: an endgame drill must have a clearly wrong choice.
ENDGAME_EV_GAP_MIN = 1.2
# Fold's net EV placing this high (1-based) among all actions marks a defense drill.
DEFENSE_FOLD_RANK = 2


def _pressure(position: QuizPosition) -> bool:
    return position.wall_remaining <= ENDGAME_WALL_MAX and (
        position.shanten <= ENDGAME_SHANTEN_MAX
        or any(opponent.declared for opponent in position.opponents)
    )


def _tag(ranked: list[EVRankEntry]) -> str:
    """"defense" when policy EV is within the top defense teaching band.

    ``ev_rank`` keeps the defense-policy record out of the discard-table order,
    so the tag is recomputed from policy EV rather than list position.
    """
    fold = next(entry for entry in ranked if entry.is_fold)
    beaten_by = sum(1 for entry in ranked if not entry.is_fold and entry.net_ev > fold.net_ev)
    return "defense" if beaten_by < DEFENSE_FOLD_RANK else "attack"
