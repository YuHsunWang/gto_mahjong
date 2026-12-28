"""The stored drill questions still show their table and still have one clear answer."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from scripts import build_drill_bank
from server import api
from taimahjong import drill_bank, endgame, quiz
from taimahjong.analysis import AnalysisContext, CalibrationProvider
from taimahjong.config import GameConfig
from taimahjong.tiles import format_tiles

BANK = drill_bank.load()
# A few questions for the nightly run; scripts/build_drill_bank.py --check does all.
CASES = [(mode, number) for mode in drill_bank.MODES for number in (50, 150)]


def test_the_bank_has_enough_different_questions():
    for mode in drill_bank.MODES:
        assert len(BANK[mode]) >= 100
        # One per game, so two questions never come from the same table.
        assert len({question.game_seed for question in BANK[mode]}) == len(BANK[mode])
    decisions = [(question.game_seed, question.index) for mode in drill_bank.MODES for question in BANK[mode]]
    assert len(set(decisions)) == len(decisions)


def test_counting_past_the_last_question_starts_again():
    total = len(BANK["quiz"])
    assert [drill_bank.question_number("quiz", value) for value in (1, total, total + 1)] == [1, total, 1]


@pytest.mark.parametrize("mode", drill_bank.MODES)
def test_questions_replay_to_the_stored_hand(mode):
    # The game is replayed by the current engine: a changed policy moves the
    # decision, and then every stored verdict is about some other table.
    step = max(1, len(BANK[mode]) // 8)
    for number in range(1, len(BANK[mode]) + 1, step):
        found, position = drill_bank.question(mode, number)
        assert format_tiles(position.hand) == found.hand
        assert quiz._interesting(position) if mode == "quiz" else endgame._pressure(position)


def test_a_stale_question_is_refused(monkeypatch):
    other_table = [drill_bank.question("quiz", 1)[1]] * 200
    monkeypatch.setattr(drill_bank, "game_positions", lambda seed: other_table)
    drill_bank.question.cache_clear()
    with pytest.raises(RuntimeError, match="rebuild"):
        drill_bank.question("quiz", 2)
    drill_bank.question.cache_clear()


@pytest.mark.parametrize(("third", "kept"), [(1.0, True), (4.0, False)])
def test_a_question_is_kept_only_if_no_other_tile_wins_the_second_simulation(monkeypatch, third, kept):
    # Shown order 0, 1, 2; under the fresh seed only the third tile may move up.
    def entry(tile, ev):
        return SimpleNamespace(discard=tile, is_fold=False, trial_values=(ev,) * 4, trial_strata=())

    fresh = [entry(0, 3.0), entry(1, 2.0), entry(2, third)]
    monkeypatch.setattr(quiz, "_rank", lambda *_args, **_kwargs: fresh)
    monkeypatch.setattr(build_drill_bank, "ev_rank", lambda *_args, **_kwargs: fresh)
    monkeypatch.setattr(build_drill_bank, "evaluate_discard", lambda _hand, tile, *_args, **_kwargs: fresh[tile])
    position = drill_bank.question("quiz", 1)[1]
    assert build_drill_bank._confirmed(position, AnalysisContext()) is kept


def test_a_question_keeps_its_table_and_number_under_both_schemes(monkeypatch):
    monkeypatch.setattr(api, "_PRECOMPUTER", None)
    client = TestClient(api.app)
    total = len(BANK["quiz"])
    shown = [
        client.post("/api/quiz/new", json={"seed": total + 3, "scheme": scheme}).json()["position"]
        for scheme in ("3-1", "5-2")
    ]
    assert shown[0] == shown[1]
    assert shown[0]["seed"] == 3  # what the player sees, and what grading takes back


def test_grading_waits_for_the_ranking_started_with_the_question(monkeypatch):
    monkeypatch.setattr(quiz, "REFINE_SIMS", 3)
    monkeypatch.setattr(api, "_PRECOMPUTER", api._Precomputer())
    monkeypatch.setattr(api, "_DRILL_RANKING", None)
    quiz._display_rank_cached.cache_clear()
    client = TestClient(api.app)
    position = client.post("/api/quiz/new", json={"seed": 1}).json()["position"]
    assert api._DRILL_RANKING is not None, "the ranking starts before the player answers"
    tile = next(tile for tile, count in enumerate(position["hand"]) if count)
    assert client.post("/api/quiz/grade", json={"seed": 1, "tile": tile}).status_code == 200
    assert quiz._display_rank_cached.cache_info().misses == 1
    quiz._display_rank_cached.cache_clear()


@pytest.mark.slow
@pytest.mark.parametrize("scheme", ["3-1", "5-2"])
@pytest.mark.parametrize(("mode", "number"), CASES)
def test_every_answer_gets_a_clear_ranking(mode, number, scheme):
    calibration = CalibrationProvider(drill_bank.BANK_PATH.parent / "calibration.json").load()
    context = AnalysisContext(GameConfig.from_id(scheme), calibration)
    found, position = drill_bank.question(mode, number)
    for tile, count in enumerate(position.hand):
        if count:
            assert quiz.grade(position, tile, analysis=context).ranking_state == "clear", (mode, number, tile)
    if mode == "endgame":
        assert endgame._tag(quiz._full_rank(position, analysis=context)) == found.tag(scheme)
