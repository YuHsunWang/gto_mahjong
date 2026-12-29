"""Interactive trainer generator: termination, determinism, and call decisions."""

import pytest

from taimahjong.config import DEFAULT_RULES, RulesConfig
from taimahjong.danger import DeclaredKong, DeclaredMeld
from taimahjong.quiz import grade
from taimahjong.trainer import (
    CallOption,
    KongOption,
    TrainerCallDecision,
    TrainerWinDecision,
    TrainerDecision,
    TrainerKongDecision,
    TrainerOutcome,
    _human_call_options,
    _outcome,
    _human_kong_options,
    evaluate_call,
    evaluate_kong,
    play_trainer,
)


def _discard_drawn(position):
    if position.drawn_tile is not None and position.hand[position.drawn_tile]:
        return position.drawn_tile
    return next(tile for tile, count in enumerate(position.hand) if count)


@pytest.mark.parametrize("menqing_three", [False, True])
@pytest.mark.parametrize("outcome", ["tsumo", "ron"])
def test_trainer_last_live_win_reports_one_extra_tai(monkeypatch, menqing_three, outcome):
    from dataclasses import replace
    from random import Random

    from taimahjong.tiles import parse_tiles

    tile = 19  # 2s
    waiting = list(parse_tiles("111m456789p234s55789s"))
    waiting[tile] -= 1
    hand_tiles = [index for index, copies in enumerate(waiting) for _ in range(copies)]
    scattered = parse_tiles("147m147p147s1234567z")
    scattered_tiles = [index for index, copies in enumerate(scattered) for _ in range(copies)]
    winner = 0 if outcome == "tsumo" else 1
    hands = [hand_tiles if seat == winner else scattered_tiles for seat in range(4)]
    rules = replace(DEFAULT_RULES, menqing_self_draw_three=menqing_three)

    def run(live_tiles, configured_rules=rules):
        def fixed_wall(_rng, tiles):
            # Deal the waiting hand to the winner; reserve 14 dead tiles.
            dealt = [hands[seat][index] for index in range(16) for seat in range(4)]
            tiles[:] = [tile] * live_tiles + [0] * 14 + list(reversed(dealt))

        monkeypatch.setattr(Random, "shuffle", fixed_wall)
        game = play_trainer(1, human_seat=winner, rules=configured_rules)
        item = next(game)
        return game.send(True) if isinstance(item, TrainerWinDecision) else item

    # The bot discards its draw, allowing seat 1 to win immediately by ron.
    if outcome == "ron":
        import taimahjong.trainer as trainer

        monkeypatch.setattr(
            trainer, "_choose_discard", lambda _seat, drawn, *_, **_kwargs: (drawn, False),
        )

    ordinary = run(2)
    last = run(1)
    default = run(1, DEFAULT_RULES)
    assert isinstance(last, TrainerOutcome)
    assert last.outcome == ordinary.outcome == outcome
    assert last.human_won
    payment_legs = 3 if outcome == "tsumo" else 1
    assert last.point_delta == ordinary.point_delta + payment_legs
    missing_bonus = 3 * int(not menqing_three) if outcome == "tsumo" else 0
    assert default.point_delta == last.point_delta + missing_bonus


def _deal_waiting_hand(monkeypatch, winner, draws):
    """Give ``winner`` a hand waiting on 2s and stack the wall; nobody declares, bots discard what they draw."""
    from random import Random
    from types import SimpleNamespace

    import taimahjong.selfplay as selfplay
    import taimahjong.trainer as trainer
    from taimahjong.tiles import parse_tiles

    def tiles_of(text):
        return [index for index, copies in enumerate(parse_tiles(text)) for _ in range(copies)]

    waiting, scattered = tiles_of("111m456789p34s55789s"), tiles_of("147m147p147s1234567z")
    hands = [waiting if seat == winner else scattered for seat in range(4)]

    def stacked(_rng, tiles):
        dealt = [hands[seat][index] for index in range(16) for seat in range(4)]
        tiles[:] = list(reversed(draws)) + [0] * 14 + list(reversed(dealt))

    monkeypatch.setattr(Random, "shuffle", stacked)
    # The stacked wall is not a real deck, so skip the checks and advice that count its tiles.
    monkeypatch.setattr(selfplay, "_assert_conservation", lambda *_: None)
    monkeypatch.setattr(trainer, "_declaration_advice", lambda *_, **__: SimpleNamespace(should_declare=False))
    for module in (selfplay, trainer):
        monkeypatch.setattr(module, "_choose_discard", lambda _seat, drawn, *_, **__: (drawn, False))


@pytest.mark.parametrize("winner, tai, name", [(0, 16, "天胡"), (1, 8, "地胡"), (3, 8, "地胡")])
def test_winning_on_the_first_draw_scores_heavenly_or_earthly(monkeypatch, winner, tai, name):
    """Owner's ruling (2026-12-24): live hands score 天胡/地胡, on the first draw only."""
    from taimahjong.selfplay import play_game

    blank, winning = 33, 19  # 7z helps nobody; 2s completes the waiting hand
    _deal_waiting_hand(monkeypatch, winner, [blank] * winner + [winning] + [blank] * 8)
    first = next(play_trainer(1, human_seat=winner))
    items = {label: value for label, value in first.score.items if name in label}
    assert list(items.values()) == [tai]
    robot = play_game(1)
    assert (robot.outcome, robot.winner, robot.value_units) == ("tsumo", winner, first.winner_value)

    _deal_waiting_hand(monkeypatch, winner, [blank] * (winner + 4) + [winning] + [blank] * 8)
    game = play_trainer(1, human_seat=winner)
    next(game)
    second = game.send(blank)
    assert (second.outcome, second.winner) == ("tsumo", winner)
    assert second.score.total_tai == first.score.total_tai - tai


def test_a_call_or_kong_by_anyone_ends_the_first_draw_window():
    from taimahjong.selfplay import Player, _is_first_draw

    def table(**changes):
        return [Player("attack", **(changes if seat == 2 else {})) for seat in range(4)]

    assert _is_first_draw(table(), 1)
    assert _is_first_draw(table(discards=1), 1)  # another seat's plain discard does not matter
    assert not _is_first_draw(table(discards=1), 2)
    assert not _is_first_draw(table(melds=[(0, 0, 0)]), 1)
    assert not _is_first_draw(table(kongs=[(0, True)]), 1)


def _play(seed, pick, call_pick=lambda decision: None):
    """Drive one game; ``pick`` chooses each discard, ``call_pick`` each call
    (default: pass every call, so the human stays concealed)."""
    gen = play_trainer(seed, human_seat=0)
    item = next(gen)
    decisions = []
    while not isinstance(item, TrainerOutcome):
        if isinstance(item, TrainerDecision):
            decisions.append(item.position)
            item = gen.send(pick(item.position))
        else:
            item = gen.send(call_pick(item))
    return decisions, item


def test_human_gets_no_discard_calls_with_four_or_fewer_live_tiles(monkeypatch):
    # House rule (owner, 2026-11-27): the <= 4 live-tile cutoff also hides the
    # human's chi/pon/大明槓 prompt; read the generator's wall when it asks.
    import sys
    import taimahjong.trainer as trainer_module
    seen = []
    real = trainer_module._human_call_options

    def spy(*args, **kwargs):
        seen.append(len(sys._getframe(1).f_locals["wall"]))
        return real(*args, **kwargs)

    monkeypatch.setattr(trainer_module, "_human_call_options", spy)
    outcomes = [_play(seed, _discard_drawn)[1].outcome for seed in range(1, 16)]
    assert "draw" in outcomes
    assert seen and min(seen) > 4


def test_trainer_games_terminate_with_valid_outcomes():
    for seed in range(1, 16):
        decisions, outcome = _play(seed, _discard_drawn)  # passes all calls
        assert outcome.outcome in {"tsumo", "ron", "draw"}
        assert outcome.turns > 0
        # Passing every call keeps the human concealed: no declared meld.
        for position in decisions:
            assert position.own_melds == ()
        if outcome.human_dealt_in:
            assert outcome.outcome == "ron"


def test_trainer_is_deterministic_for_a_fixed_policy():
    a_decisions, a_outcome = _play(7, _discard_drawn)
    b_decisions, b_outcome = _play(7, _discard_drawn)
    assert [p.hand for p in a_decisions] == [p.hand for p in b_decisions]
    assert a_outcome == b_outcome


def test_trainer_reports_auto_declaration_when_human_choices_stop():
    from taimahjong.ukeire import discard_analysis

    def discard_to_tenpai(position):
        return discard_analysis(
            position.hand, len(position.own_melds) + len(position.own_kongs),
            position.public_counts,
        )[0].discard

    decisions, outcome = _play(2419, discard_to_tenpai)

    assert len(decisions) == 1
    assert decisions[0].migi_declared is False
    # The advice rule locks this dealer's hand after the first discard. With
    # no more human choices, the terminal state must explain the auto-lock.
    assert outcome.migi_declared is True


# Grades a batch of generated trainer positions (~21s).
@pytest.mark.slow
def test_trainer_positions_are_gradeable():
    decisions, _ = _play(3, _discard_drawn)
    assert decisions, "seed 3 should present at least one human decision"
    result = grade(decisions[0], _discard_drawn(decisions[0]))
    assert result.verdict in {"best", "good", "inaccuracy", "mistake"}
    if result.verdict == "best":
        assert result.ev_delta <= 0.0
    else:
        assert result.ev_delta > 0.0


def test_trainer_rejects_illegal_discard():
    gen = play_trainer(5, human_seat=0)
    position = next(gen).position  # dealer's first action is always a discard
    assert position.opening_live_draw is True
    missing = next(tile for tile, count in enumerate(position.hand) if count == 0)
    with pytest.raises(ValueError):
        gen.send(missing)


def test_trainer_validates_arguments():
    with pytest.raises(ValueError):
        next(play_trainer(1, human_seat=4))
    with pytest.raises(ValueError):
        next(play_trainer(True))


# --- Phase 2a: pon/chi call decisions ---

def test_human_is_offered_legal_pon_that_does_not_improve_shanten():
    from taimahjong.selfplay import Player, _cached_analysis, _cached_shanten
    from taimahjong.tiles import parse_tiles

    hand = parse_tiles("449m1124456p4578s13z")
    player = Player("attack", hand=list(hand))
    tile = next(index for index, count in enumerate(parse_tiles("4p")) if count)
    post_call = list(hand)
    post_call[tile] -= 2

    assert _cached_analysis(tuple(post_call), 1, (0,) * 34)[0].shanten_after == _cached_shanten(hand, 0)
    assert CallOption("pon", (tile, tile, tile), (tile, tile)) in _human_call_options(
        player, tile, is_next_seat=False,
    )


def test_human_is_offered_open_kong_on_opponents_discard():
    from taimahjong.selfplay import Player
    from taimahjong.tiles import parse_tiles

    hand = parse_tiles("11123456m123p123s11z")
    player = Player("attack", hand=list(hand))
    tile = next(index for index, count in enumerate(parse_tiles("1m")) if count)

    assert CallOption("kong", (tile, tile, tile, tile), (tile, tile, tile)) in _human_call_options(
        player, tile, is_next_seat=False,
    )


@pytest.mark.parametrize("kind", ["pon", "chi"])
@pytest.mark.parametrize("refined", [False, True])
def test_post_call_world_counts_consumed_tiles_and_claimed_discard_once(monkeypatch, kind, refined):
    import taimahjong.ev as ev
    import taimahjong.trainer as trainer
    from taimahjong.danger import RiverEntry
    from taimahjong.selfplay import Player, _public_counts
    from taimahjong.tiles import parse_tiles

    hand = parse_tiles("449m1124456p4578s13z")
    pon_tile = next(tile for tile, count in enumerate(parse_tiles("4p")) if count)
    offered = pon_tile if kind == "pon" else pon_tile - 1
    option = (
        CallOption("pon", (offered,) * 3, (offered,) * 2)
        if kind == "pon"
        else CallOption("chi", (offered - 1, offered, offered + 1), (offered - 1, offered + 1))
    )
    players = [Player("attack", hand=list(hand))] + [Player("attack") for _ in range(3)]
    players[1].river.append(RiverEntry(offered, "tedashi"))
    players[1].discards = 1
    position = trainer._trainer_position(0, offered, players, 4, 1)
    decision = TrainerCallDecision(position, offered, 1, (option,))
    assert position.public_counts[offered] == 1

    # The hypothetical EV world must agree with actually applying the call:
    # remove the claimed river entry and expose the complete meld exactly once.
    trainer._apply_call(players[0], players[1], option)
    expected_public = _public_counts(players)
    assert expected_public[offered] == (3 if kind == "pon" else 1)

    class WorldChecked(Exception):
        pass

    def check_world(post, public, *_args, **_kwargs):
        assert public == expected_public
        assert post == tuple(players[0].hand)
        if kind == "pon":
            assert 4 - post[offered] - public[offered] == 1
        raise WorldChecked

    monkeypatch.setattr(ev, "_production_worlds", check_world)
    with pytest.raises(WorldChecked):
        if refined:
            discard = next(tile for tile, count in enumerate(players[0].hand) if count)
            trainer._refine_call_discard(decision, option, discard, 41, 1)
        else:
            trainer._option_rank(decision, option, 41, 1)
    assert position.hand == hand
    assert position.public_counts[offered] == 1


def _open_kong_offer():
    """A tenpai-ish hand offered 大明槓 or 碰 on 1m, one draw before the end."""
    from dataclasses import replace

    from taimahjong.selfplay import _cached_shanten
    from taimahjong.tiles import parse_tiles

    hand = parse_tiles("11123456m123p123s11z")
    tile = 0
    position = replace(
        next(play_trainer(1)).position,
        hand=hand,
        own_melds=(),
        own_kongs=(),
        public_counts=tuple(int(index == tile) for index in range(34)),
        visible_counts=hand,
        shanten=_cached_shanten(hand, 0),
        draws_remaining=1,
    )
    return TrainerCallDecision(position, tile, discarder=1, options=(
        CallOption("kong", (tile,) * 4, (tile,) * 3), CallOption("pon", (tile,) * 3, (tile,) * 2),
    ))


def test_an_offered_open_kong_is_not_simulated_unless_it_is_taken(monkeypatch):
    # It ranks a hand per replacement tile, by far the slowest value on the
    # screen, so 過 and 碰 must not wait for it.
    import taimahjong.trainer as trainer

    monkeypatch.setattr(trainer.quiz, "EV_SIMS", 1)
    monkeypatch.setattr(trainer.quiz, "REFINE_SIMS", 2)
    monkeypatch.setattr(trainer.quiz, "ESCALATE_SIMS", 3)

    def simulated(*_args, **_kwargs):
        raise AssertionError("the 大明槓 was simulated")

    monkeypatch.setattr(trainer, "_open_kong_estimate", simulated)
    evaluation = evaluate_call(_open_kong_offer(), seed=41)
    assert evaluation.option_evs[0] is None and evaluation.option_evs[1] is not None
    assert evaluation.best_index in (None, 1)
    assert 0 not in evaluation.indistinguishable_indices
    for choice in (None, 1):
        assert evaluation.verdict_for(choice).verdict in {"best", "good", "inaccuracy", "mistake"}


@pytest.mark.parametrize("kong, graded", [
    # (mean, standard error) around 過 = 1.0 ± 0.05; 碰 is worth less.
    ((-1.0, 0.05), ("mistake", 2.0)),  # clearly worse
    ((3.0, 0.05), ("best", 0.0)),  # clearly better
    ((0.7, 0.15), None),  # 0.3 worse, but the noise alone could do that
    ((1.0, 0.0), None),  # the same
])
def test_a_taken_open_kong_is_graded_only_when_the_gap_is_larger_than_its_noise(monkeypatch, kong, graded):
    from types import SimpleNamespace

    import taimahjong.trainer as trainer

    def estimate(mean):
        return SimpleNamespace(
            net_ev=mean, trial_values=(mean + 0.5, mean - 0.5) * 50, trial_strata=tuple(range(100)),
        )

    monkeypatch.setattr(trainer, "_option_rank", lambda *_args: (0.0, 1))
    monkeypatch.setattr(trainer, "_pass_estimate", lambda *_args: estimate(1.0))
    monkeypatch.setattr(trainer, "_refine_call_discard", lambda *_args: estimate(0.2))
    monkeypatch.setattr(trainer, "_open_kong_estimate", lambda *_args: kong)
    evaluation = trainer.evaluate_open_kong(_open_kong_offer(), 0, seed=41)
    if graded is None:
        assert evaluation is None
        return
    verdict = evaluation.verdict_for(0)
    assert (verdict.verdict, verdict.ev_loss) == (graded[0], pytest.approx(graded[1]))
    assert evaluation.option_evs == pytest.approx((kong[0], 0.2))
    assert evaluation.best_index == (0 if graded[0] == "best" else None)
    # 過 and 碰 may be close to each other; the kong's own grade is not 差不多.
    assert evaluation.ranking_state == "clear" and not evaluation.indistinguishable_indices


def test_repeated_deals_do_not_count_as_new_evidence_against_an_open_kong(monkeypatch):
    """過 is valued on more trials than opponents' deals. Two deals seen 50 times
    each say little, however many trials there are."""
    from types import SimpleNamespace

    import taimahjong.trainer as trainer

    monkeypatch.setattr(trainer, "_option_rank", lambda *_args: (0.0, 1))
    monkeypatch.setattr(trainer, "_refine_call_discard", lambda *_args: SimpleNamespace(
        net_ev=0.2, trial_values=(0.2,) * 100, trial_strata=(0, 1) * 50,
    ))
    monkeypatch.setattr(trainer, "_pass_estimate", lambda *_args: SimpleNamespace(
        net_ev=1.0, trial_values=(1.5, 0.5) * 50, trial_strata=(0, 1) * 50,
    ))
    monkeypatch.setattr(trainer, "_open_kong_estimate", lambda *_args: (0.0, 0.05))
    assert trainer.evaluate_open_kong(_open_kong_offer(), 0, seed=41) is None


def test_open_kong_weighs_each_replacement_by_its_unseen_copies(monkeypatch):
    """The trials are shared out by copies, but a tile's weight must be exact,
    and its discard must not be chosen on the numbers that value it."""
    from types import SimpleNamespace

    import taimahjong.trainer as trainer
    from taimahjong.ukeire import discard_analysis

    decision = _open_kong_offer()
    hand = list(decision.position.hand)
    hand[0] = 0
    seen = {}

    def value(drawn, discard, _views, public, declared, _turns, sims, seed, *_args, **_kwargs):
        tile = next(index for index in range(34) if drawn[index] > hand[index])
        seen[tile] = sims, seed
        assert discard == discard_analysis(drawn, declared, public)[0].discard
        return SimpleNamespace(trial_values=(float(tile),) * sims)

    monkeypatch.setattr(trainer, "evaluate_discard", value)
    monkeypatch.setattr(trainer, "_settlement", lambda *args, **_kwargs: ([float(args[5])] * 4, None))
    mean, error = trainer._open_kong_estimate(decision, decision.options[0], 41, 300)
    copies = [0] + [4 - count for count in hand[1:]]
    assert mean == pytest.approx(sum(tile * n for tile, n in enumerate(copies)) / sum(copies))
    assert error == 0.0
    assert len({seed for _, seed in seen.values()}) == len(seen) > 20
    assert sum(sims for sims, _ in seen.values()) == pytest.approx(300, abs=20)


def test_taking_open_kong_draws_replacement_and_records_kong():
    # Seed 71 restores an open-kong call after the flowerless dead-wall deal shift.
    gen = play_trainer(71, human_seat=0)
    item = next(gen)
    while not isinstance(item, TrainerCallDecision):
        choice = _discard_drawn(item.position) if isinstance(item, TrainerDecision) else None
        item = gen.send(choice)

    option_index = next(
        index for index, option in enumerate(item.options) if option.kind == "kong"
    )
    kong_tile = item.offered_tile
    discarder = item.discarder
    item = gen.send(option_index)
    if isinstance(item, TrainerKongDecision):
        item = gen.send(None)

    assert isinstance(item, TrainerDecision)
    assert item.position.opening_live_draw is False
    assert item.position.drawn_tile is not None
    assert item.position.own_kongs == ((kong_tile, False),)
    kong = item.position.own_kongs[0]
    assert isinstance(kong, DeclaredKong)
    assert kong.called_from_seat == discarder
    assert kong.called_from_discard_number == 2


def _first_call(seed_range=range(1, 20)):
    """Return the first TrainerCallDecision offered, passing everything before."""
    for seed in seed_range:
        gen = play_trainer(seed, human_seat=0)
        item = next(gen)
        while not isinstance(item, TrainerOutcome):
            if isinstance(item, TrainerCallDecision):
                return item
            item = gen.send(_discard_drawn(item.position) if isinstance(item, TrainerDecision) else None)
    return None


def test_trainer_offers_and_evaluates_call_decisions():
    decision = _first_call()
    assert decision is not None, "expected a call decision in seeds 1-19"
    assert decision.position.opening_live_draw is False
    assert decision.options, "a call decision must offer at least one legal call"
    assert all(option.kind in {"kong", "pon", "chi"} for option in decision.options)
    # Every consumed tile is actually held; the meld includes the offered tile.
    for option in decision.options:
        for consumed in option.consumed:
            assert decision.position.hand[consumed] > 0
        assert decision.offered_tile in option.meld
    evaluation = evaluate_call(decision)
    assert len(evaluation.option_evs) == len(decision.options)
    assert evaluation.best_index is None or 0 <= evaluation.best_index < len(decision.options)
    result = evaluation.verdict_for(None)
    assert result.verdict in {"best", "good", "inaccuracy", "mistake"}
    # Verdict rests on best/chosen re-estimated (escalated near a boundary); like
    # the discard grader, ev_delta <= 0 exactly when chosen is the best action.
    assert (result.ev_delta <= 0.0) == (result.verdict == "best")


def test_evaluate_call_is_deterministic_and_refines_best_and_chosen():
    decision = _first_call()
    assert decision is not None, "expected a call decision in seeds 1-19"
    a = evaluate_call(decision)
    b = evaluate_call(decision)
    # Fixed CRN base seed -> identical refined best and verdict for passing.
    assert a.best_ev == b.best_ev
    assert a.best_index == b.best_index
    assert a.verdict_for(None) == b.verdict_for(None)
    # Choosing the best action yields exactly zero delta (same refined estimate).
    best = a.verdict_for(a.best_index)
    assert best.verdict == "best" and best.ev_delta == 0.0 and best.marginal is False


def test_call_ev_treats_the_consumed_hand_tiles_as_public(monkeypatch):
    # After a pon/chi the two hand tiles in the meld are public. If the EV call
    # leaves them out of the visible counts, the world sampler deals those
    # copies again; the actor can then draw a fifth copy and score_hand raises,
    # which left trainer seeds 5, 6 and 8 (human seat 1) stuck on a call.
    from dataclasses import replace
    from types import SimpleNamespace

    import taimahjong.trainer as trainer
    from taimahjong.tiles import parse_tiles

    one_man, east = 0, 27
    position = replace(
        next(play_trainer(1)).position,
        hand=parse_tiles("11234567m123p123s12z"),
        own_melds=(),
        own_kongs=(),
        public_counts=tuple(1 if tile == one_man else 0 for tile in range(34)),
    )
    option = CallOption("pon", (one_man,) * 3, (one_man,) * 2)
    decision = TrainerCallDecision(position, one_man, discarder=3, options=(option,))
    seen = []

    def capture_rank(counts, opponents, visible, *args, **kwargs):
        seen.append((tuple(counts), tuple(visible)))
        return []

    def capture_discard(counts, discard, opponents, visible, *args, **kwargs):
        seen.append((tuple(counts), tuple(visible)))
        return SimpleNamespace(net_ev=0.0)

    monkeypatch.setattr(trainer, "ev_rank", capture_rank)
    monkeypatch.setattr(trainer, "evaluate_discard", capture_discard)
    trainer._option_rank(decision, option, 1, 1)
    trainer._refine_option(decision, option, east, 1, 1)

    assert len(seen) == 2
    for counts, visible in seen:
        # Two copies moved from the hand into the meld and the offered copy is
        # already public: three 一萬 are accounted for, one is unseen.
        assert counts[one_man] + visible[one_man] == 3
        assert [h + v for h, v in zip(counts, visible)] == [
            h + v for h, v in zip(position.hand, position.public_counts)
        ]


def test_call_grading_prices_pass_and_options_with_the_same_calibration(monkeypatch):
    # A call verdict subtracts the chosen action's EV from the best action's.
    # When passing is best it must be refined under the same calibration as
    # the options; a pass refined without it compared two different models
    # and flipped verdicts (inaccuracy -> best in the 10/4 review).
    import taimahjong.trainer as trainer
    from taimahjong.analysis import AnalysisContext, CalibrationContext

    calibration = object()
    analysis = AnalysisContext(calibration=CalibrationContext("test-table", calibration))
    pass_calibrations = []

    def fake_pass_estimate(decision, base_seed, sims, scheme, used=None, *_args):
        from types import SimpleNamespace
        pass_calibrations.append(used)
        return SimpleNamespace(net_ev=0.0, trial_values=(), trial_strata=())

    option_calibrations = []

    def fake_option(decision, option, discard, base_seed, sims, scheme, used=None, *_args):
        option_calibrations.append(used)
        return -1.0

    monkeypatch.setattr(trainer, "_pass_estimate", fake_pass_estimate)
    monkeypatch.setattr(trainer, "_refine_option", fake_option)
    monkeypatch.setattr(trainer, "_option_rank", lambda *args, **kwargs: (-1.0, None))
    decision = _first_call()
    assert decision is not None, "expected a call decision in seeds 1-19"

    evaluation = evaluate_call(decision, analysis=analysis)

    assert evaluation.best_index is None
    assert len(pass_calibrations) == 1  # DEV-249 reuses the refined table estimate.
    assert option_calibrations
    assert all(used is calibration for used in pass_calibrations + option_calibrations)


def test_call_ev_credits_dealer_tai_for_dealer_seat():
    # Seat 0 is the dealer, so every payment leg between the dealer and anyone
    # else carries the 莊 premium. The call-EV path (pass/option value) must
    # price it just like the discard grader does; a regression that drops the
    # dealer flag biases the pass-vs-call ev_delta that decides borderline call
    # verdicts. Asserting the flag *reaches* the valuation is the point — not
    # which way it moves, which depends on how often this hand wins.
    from dataclasses import replace

    from taimahjong.ev import WinValueContext, evaluate_pass
    from taimahjong.quiz import _evaluation_seed, _score_template
    from taimahjong.trainer import _pass_ev

    decision = _first_call()
    assert decision is not None, "expected a call decision in seeds 1-19"
    position = decision.position
    assert position.is_dealer, "human_seat 0 is the dealer in the trainer model"
    base = _evaluation_seed(position)
    template = _score_template(position)
    assert template.context.dealer is True

    def pass_ev(context: WinValueContext) -> float:
        return evaluate_pass(
            position.hand,
            [opponent.view() for opponent in position.opponents],
            position.public_counts,
            len(position.own_melds) + len(position.own_kongs),
            position.draws_remaining,
            200,
            base,
            context,
            next_seat=(decision.discarder + 1) % 4,
        ).net_ev

    stripped = replace(
        template,
        context=replace(template.context, dealer=False, dealer_streak=0, seat_wind=None),
    )
    assert _pass_ev(decision, base, 200) == pass_ev(template)
    assert pass_ev(template) != pass_ev(stripped), (
        "dropping the dealer flag must change the pass valuation"
    )


def test_dealer_streak_is_priced_on_every_payment_leg():
    # 連莊拉莊 is bilateral: the dealer collects the premium on a win and pays it
    # on every leg they lose. Settlement adds it per leg and nothing about play
    # depends on the streak, so under one seed the pass EV must be exactly
    # linear in the streak. A premium applied to only some legs — or dropped on
    # the paying side — breaks that linearity even when the sign looks right.
    from dataclasses import replace

    from taimahjong.quiz import _evaluation_seed
    from taimahjong.trainer import _pass_ev

    decision = _first_call()
    assert decision is not None
    base = _evaluation_seed(decision.position)
    evs = []
    for streak in (0, 2, 4):
        position = replace(decision.position, dealer_streak=streak)
        assert position.is_dealer
        evs.append(_pass_ev(replace(decision, position=position), base, 200))

    assert len(set(evs)) == 3, "each 連莊 increment must move the valuation"
    first, second = evs[1] - evs[0], evs[2] - evs[1]
    assert first == pytest.approx(second), (
        f"streak must price linearly per leg; got steps {first} and {second}"
    )


def test_taking_a_call_opens_hand_and_game_terminates():
    for seed in range(1, 20):
        gen = play_trainer(seed, human_seat=0)
        item = next(gen)
        took = saw_open = False
        called_from = None
        while not isinstance(item, TrainerOutcome):
            if isinstance(item, TrainerCallDecision) and not took:
                took = True
                called_from = (item.discarder, item.offered_tile)
                item = gen.send(0)  # take the first offered call
            elif isinstance(item, TrainerDecision):
                if took and item.position.own_melds:
                    saw_open = True
                    meld = item.position.own_melds[-1]
                    assert isinstance(meld, DeclaredMeld)
                    assert (meld.called_from_seat, meld.called_tile) == called_from
                    assert meld.called_from_discard_number > 0
                item = gen.send(_discard_drawn(item.position))
            else:
                item = gen.send(None)
        if took:
            assert saw_open, "after calling, a later discard view should show the meld"
            assert item.outcome in {"tsumo", "ron", "draw"}
            return
    pytest.fail("no call was offered to take in seeds 1-19")


def test_trainer_rejects_invalid_call_choice():
    for seed in range(1, 20):
        gen = play_trainer(seed, human_seat=0)
        item = next(gen)
        while not isinstance(item, TrainerOutcome):
            if isinstance(item, TrainerCallDecision):
                with pytest.raises(ValueError):
                    gen.send(999)  # out-of-range option index
                return
            item = gen.send(_discard_drawn(item.position) if isinstance(item, TrainerDecision) else None)
    pytest.fail("no call decision in seeds 1-19")


# --- M6: self-draw kong decisions ---

def test_human_kong_options_use_legality_without_a_shanten_filter():
    """Four-in-hand 暗槓 and a pon's fourth 加槓 are offered even when the
    teaching evaluation may later judge the legal action unsound."""
    from taimahjong.selfplay import Player, _cached_shanten, _declared

    concealed = Player("attack")
    for tile, count in ((0, 1), (5, 1), (9, 3), (11, 1), (16, 4), (17, 2), (21, 1), (22, 1), (23, 1), (24, 1), (29, 1)):
        concealed.hand[tile] = count
    options = _human_kong_options(concealed)
    assert options == (KongOption("concealed", 16, 3),)
    assert options[0].post_shanten <= _cached_shanten(tuple(concealed.hand), _declared(concealed))

    added = Player("attack")
    added.melds.append((9, 9, 9))
    for tile, count in ((1, 1), (3, 1), (4, 1), (8, 3), (9, 1), (12, 1), (15, 1), (18, 1), (24, 2), (25, 1), (26, 1)):
        added.hand[tile] = count
    assert _human_kong_options(added) == (KongOption("added", 9, 3),)

    unsound = Player("attack")
    for tile, count in enumerate((4, 3, 3, 3, 3, 1)):
        unsound.hand[tile] = count
    assert _human_kong_options(unsound) == (KongOption("concealed", 0, 0),)


def test_kong_verdict_is_adaptive_and_deterministic(monkeypatch):
    """Kong grading keeps the call grader's CRN/adaptive-budget contract rather
    than assigning a fixed, noisy grade to a replacement-draw choice."""
    from dataclasses import replace
    import taimahjong.trainer as trainer
    from taimahjong.selfplay import _cached_shanten

    position = next(play_trainer(1)).position
    hand = [0] * 34
    for tile, count in ((0, 1), (5, 1), (9, 3), (11, 1), (16, 4), (17, 2), (21, 1), (22, 1), (23, 1), (24, 1), (29, 1)):
        hand[tile] = count
    hand_tuple = tuple(hand)
    position = replace(
        position, hand=hand_tuple, own_melds=(), public_counts=(0,) * 34,
        visible_counts=hand_tuple, shanten=_cached_shanten(hand_tuple, 0), draws_remaining=1,
    )
    decision = TrainerKongDecision(position, (KongOption("concealed", 16, 3),))
    monkeypatch.setattr(trainer.quiz, "EV_SIMS", 1)
    monkeypatch.setattr(trainer.quiz, "REFINE_SIMS", 2)
    monkeypatch.setattr(trainer.quiz, "ESCALATE_SIMS", 3)
    calls = []
    original = trainer.quiz.resolve_adaptive

    def traced(estimate, shanten, scheme):
        calls.append(shanten)
        return original(estimate, shanten, scheme)

    monkeypatch.setattr(trainer.quiz, "resolve_adaptive", traced)
    a = evaluate_kong(decision, seed=41)
    b = evaluate_kong(decision, seed=41)
    choice = 0 if a.best_index is None else None
    assert a == b
    assert a.verdict_for(choice) == b.verdict_for(choice)
    assert calls == [max(position.shanten, 3), max(position.shanten, 3)]


def _kong_position(hand_text, own_melds=(), **changes):
    from dataclasses import replace

    from taimahjong.selfplay import _cached_shanten
    from taimahjong.tiles import parse_tiles

    hand = parse_tiles(hand_text)
    position = next(play_trainer(1)).position
    fields = dict(
        hand=hand, own_melds=own_melds, own_kongs=(), public_counts=(0,) * 34,
        visible_counts=hand, shanten=_cached_shanten(hand, len(own_melds)),
        wall_remaining=40, draws_remaining=10,
    )
    fields.update(changes)
    return replace(position, **fields)


@pytest.mark.parametrize("units", [(3, 1), (5, 2)])
def test_concealed_kong_ev_settles_a_winning_replacement_with_bloom(monkeypatch, units):
    """MJ-009: a replacement that completes the hand ends the game as 槓上開花.

    Every other branch is stubbed to zero, so the option EV is exactly the
    winning share of the unseen pool times the trainer's own settlement.
    """
    import taimahjong.trainer as trainer
    from taimahjong.scoring import ScoringScheme
    from taimahjong.selfplay import Player, _cached_shanten, _settlement

    scheme = ScoringScheme(*units)
    position = _kong_position("1111z234567m234p234s5s")
    monkeypatch.setattr(trainer, "_best_discard_ev", lambda *_args, **_kwargs: 0.0)
    decision = TrainerKongDecision(position, (KongOption("concealed", 27, 0),))

    hand = list(position.hand)
    hand[27] = 0
    players = [Player("attack") for _ in range(4)]
    players[0].kongs = [(27, True)]
    expected = 0.0
    unseen = [4 - copies for copies in position.hand]
    for tile, copies in enumerate(unseen):
        completed = list(hand)
        completed[tile] += 1
        if copies and _cached_shanten(tuple(completed), 1) == -1:
            deltas, _ = _settlement(
                "tsumo", 0, None, players, tuple(completed), tile, 0, scheme,
                kong_bloom=True, wall_remaining=39,
            )
            expected += copies * deltas[0]
    assert expected > 0
    actual = trainer._kong_option_ev(decision, decision.options[0], 1, 1, scheme)
    assert actual == pytest.approx(expected / sum(unseen))


def test_open_kong_ev_settles_a_winning_replacement_without_bloom(monkeypatch):
    from types import SimpleNamespace

    import taimahjong.trainer as trainer
    from taimahjong.selfplay import Player, _cached_shanten, _settlement

    public = tuple(1 if tile == 27 else 0 for tile in range(34))
    position = _kong_position("111z234567m234p234s5s", public_counts=public)
    monkeypatch.setattr(
        trainer, "evaluate_discard", lambda *_args, **_kwargs: SimpleNamespace(trial_values=(0.0, 0.0)),
    )
    option = CallOption("kong", (27,) * 4, (27,) * 3)
    decision = TrainerCallDecision(position, 27, 3, (option,))

    hand = list(position.hand)
    hand[27] = 0
    players = [Player("attack") for _ in range(4)]
    players[0].kongs = [(27, False)]
    unseen = [4 - hand[tile] - (4 if tile == 27 else 0) for tile in range(34)]
    expected = 0.0
    for tile, copies in enumerate(unseen):
        completed = list(hand)
        completed[tile] += 1
        if copies and _cached_shanten(tuple(completed), 1) == -1:
            deltas, _ = _settlement("tsumo", 0, None, players, tuple(completed), tile)
            expected += copies * deltas[0]
    assert expected > 0
    assert trainer._open_kong_estimate(decision, option, 1, 2) == pytest.approx(
        (expected / sum(unseen), 0.0)
    )


def test_kong_backfill_shortens_the_wall_the_replacement_discard_plays_into(monkeypatch):
    """一槓一: the kong retires one live tile, which can cost a whole round."""
    import taimahjong.trainer as trainer

    position = _kong_position("1111z258m258p258s2345z", wall_remaining=12, draws_remaining=3)
    seen = []

    def traced(played, *_args, **_kwargs):
        seen.append((played.wall_remaining, played.draws_remaining))
        return 0.0

    monkeypatch.setattr(trainer, "_best_discard_ev", traced)
    decision = TrainerKongDecision(position, (KongOption("concealed", 27, 5),))
    trainer._kong_option_ev(decision, decision.options[0], 1, 1)
    assert set(seen) == {(11, 2)}


def test_kong_after_the_last_live_draw_is_worth_a_drawn_hand():
    import taimahjong.trainer as trainer

    position = _kong_position("1111z234567m234p234s5s", wall_remaining=0, draws_remaining=0)
    decision = TrainerKongDecision(position, (KongOption("concealed", 27, 0),))
    assert trainer._kong_option_ev(decision, decision.options[0], 1, 1) == 0.0


@pytest.mark.parametrize("wall_remaining", [40, 0])
def test_added_kong_ev_prices_being_robbed_before_the_replacement(monkeypatch, wall_remaining):
    """搶槓 resolves first, even when the wall is empty and the kong would draw."""
    import taimahjong.trainer as trainer

    position = _kong_position(
        "1z234567m234p234s5s", own_melds=((27, 27, 27),),
        public_counts=tuple(3 if tile == 27 else 0 for tile in range(34)),
        wall_remaining=wall_remaining, draws_remaining=wall_remaining // 4,
    )
    monkeypatch.setattr(trainer, "robbed_kong_risk", lambda *_args, **_kwargs: (0.25, -3.0))
    if wall_remaining:
        monkeypatch.setattr(trainer, "_replacement_draw_ev", lambda *_args, **_kwargs: 8.0)
    decision = TrainerKongDecision(position, (KongOption("added", 27, 0),))
    value = trainer._kong_option_ev(decision, decision.options[0], 1, 1)
    assert value == (-3.0 + 0.75 * 8.0 if wall_remaining else -3.0)


@pytest.mark.parametrize("discarder", [1, 2, 3])
def test_passing_a_call_resumes_play_after_the_discarder(monkeypatch, discarder):
    """Declining seat 3's discard gives the human the next draw, not seat 1."""
    import taimahjong.trainer as trainer

    seen = []

    def traced(*_args, **kwargs):
        seen.append(kwargs["next_seat"])
        raise StopIteration

    monkeypatch.setattr(trainer, "evaluate_pass", traced)
    decision = TrainerCallDecision(_kong_position("111z234567m234p234s5s"), 27, discarder, ())
    with pytest.raises(StopIteration):
        trainer._pass_estimate(decision, 1, 1)
    assert seen == [(discarder + 1) % 4]


def test_trainer_ev_preserves_concealed_kong_for_menqing_tai():
    from dataclasses import replace

    from taimahjong.ev import _score_value
    from taimahjong.quiz import _score_template
    from taimahjong.tiles import parse_tiles

    position = next(play_trainer(1)).position
    hand = parse_tiles("234567m234p234s55s")
    kong_tile = next(tile for tile, count in enumerate(parse_tiles("1z")) if count)
    win_tile = next(tile for tile, count in enumerate(parse_tiles("2s")) if count)
    position = replace(position, hand=hand, own_melds=(), own_kongs=((kong_tile, True),))

    # play_trainer(1) seat 0 is the dealer, and _score_value scores as a self-draw,
    # Its concealed East kong now also earns the real seat-wind tai:
    # 莊家1 + 門清自摸3 + 東風1 = 5 tai => 底3台1 value 8.
    # Disguising the kong as an exposed meld would lose 門清 and drop this to 6.
    assert _score_value(hand, win_tile, _score_template(position)) == 8


def test_human_added_kong_can_be_robbed_and_skip_reaches_discard(monkeypatch):
    """A selected 加槓 checks 搶槓 before mutation; declining it simply reaches
    the trainer's normal discard prompt."""
    import taimahjong.trainer as trainer

    forced = (KongOption("added", 0, 0),)
    monkeypatch.setattr(trainer, "_human_kong_options", lambda player: forced)

    skipped = play_trainer(1)
    item = next(skipped)
    assert isinstance(item, TrainerKongDecision)
    assert isinstance(skipped.send(None), TrainerDecision)

    monkeypatch.setattr(
        trainer, "_robbing_winners",
        lambda players, konger, tile, rules: (1,),
    )
    monkeypatch.setattr(
        trainer, "_settle_ron_winners",
        lambda *args, **kwargs: ((-5, 5, 0, 0), (5,)),
    )
    # This fixture fabricates a ron on a non-winning hand; fabricate its score
    # too, since terminal outcomes now expose the settlement's scoring result.
    from taimahjong.scoring import ScoreResult
    monkeypatch.setattr(trainer, "_cached_score_hand", lambda *args: ScoreResult((("搶槓", 1),), 1))
    robbed = play_trainer(1)
    item = next(robbed)
    assert isinstance(item, TrainerKongDecision)
    outcome = robbed.send(0)
    assert outcome.robbed_kong is True
    assert outcome.human_dealt_in is True
    assert outcome.headline == "被搶槓…"
    # Another player's kong robbed (#125): the human paid nothing, so the
    # headline must not blame them with 被搶槓.
    from dataclasses import replace
    assert replace(outcome, human_dealt_in=False).headline == "對手被別家胡（座位 1）"


# --- M4: 連莊 state machine and dealer-aware trainer positions ---

def test_streak_increments_on_dealer_win_and_draw():
    # 流局連莊 + a dealer win both keep the dealer on seat 0 and grow the streak;
    # the human's seat is unchanged. This is the rule the trainer chains between
    # hands, so it is pinned at the pure-function level.
    won = _outcome("tsumo", 0, None, human_seat=2, deltas=(3, -1, -1, -1), turns=10, dealer_streak=1)
    assert won.next_dealer_streak == 2 and won.next_human_seat == 2
    drawn = _outcome("draw", None, None, human_seat=2, deltas=(0, 0, 0, 0), turns=18, dealer_streak=0)
    assert drawn.next_dealer_streak == 1 and drawn.next_human_seat == 2


def test_streak_resets_and_rotates_human_on_dealer_loss():
    # A non-dealer win passes dealership to the dealer's 下家 (seat 1, next in
    # turn order). The engine keeps the dealer on seat 0, so the human's index
    # drops by one: 下家 deals next, the old dealer becomes the new 上家.
    def next_seat(human_seat):
        out = _outcome("ron", 1, 2, human_seat=human_seat, deltas=(0, 5, -5, 0), turns=12, dealer_streak=3)
        assert out.next_dealer_streak == 0
        return out.next_human_seat

    assert next_seat(1) == 0
    assert next_seat(0) == 3
    assert next_seat(3) == 2


def test_dealer_continuation_rules_are_explicit_and_applied():
    rules = RulesConfig(
        rules_id="no-repeat-v1",
        dealer_continues_on_draw=False,
        dealer_continues_on_win=False,
    )
    drawn = _outcome(
        "draw", None, None, human_seat=2, deltas=(0, 0, 0, 0),
        turns=18, dealer_streak=2, rules=rules,
    )
    dealer_win = _outcome(
        "tsumo", 0, None, human_seat=2, deltas=(3, -1, -1, -1),
        turns=10, dealer_streak=2, rules=rules,
    )

    assert drawn.next_dealer_streak == dealer_win.next_dealer_streak == 0
    assert drawn.next_human_seat == dealer_win.next_human_seat == 1
    assert DEFAULT_RULES.dealer_continues_on_draw
    assert DEFAULT_RULES.dealer_continues_on_win


def test_streak_raises_dealer_opponent_value_in_a_trainer_position():
    # Sitting as 莊的下家 (human seat 1), the dealer is an opponent. The same
    # first position at streak 0 vs 2 must price that dealer opponent higher, so
    # the trainer actually teaches the 連莊 premium rather than only displaying it.
    from taimahjong.ev import opponent_value_estimate

    def first_dealer_view(streak):
        gen = play_trainer(1, human_seat=1, dealer_streak=streak)
        item = next(gen)
        while not isinstance(item, TrainerDecision):
            item = gen.send(None if isinstance(item, (TrainerCallDecision, TrainerKongDecision)) else _discard_drawn(item.position))
        dealer = next(opponent for opponent in item.position.opponents if opponent.seat == 0)
        return dealer.view()

    view0, view2 = first_dealer_view(0), first_dealer_view(2)
    assert view0.dealer_streak == 0 and view2.dealer_streak == 2
    assert opponent_value_estimate(view2) > opponent_value_estimate(view0)


def test_call_table_uses_refined_values_and_marks_only_unresolved_actions(monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace
    import taimahjong.trainer as trainer

    decision = _first_call()
    decision = replace(decision, options=(decision.options[0],) * 2)
    estimate = lambda ev: SimpleNamespace(net_ev=ev, trial_values=(ev,) * 4, trial_strata=())
    monkeypatch.setattr(trainer, "_option_rank", lambda *_args: (10.0, 0))
    monkeypatch.setattr(trainer, "_pass_estimate", lambda *_args: estimate(1.0))
    calls = []

    def refine(_decision, _option, _discard, _seed, sims, *_args):
        calls.append(sims)
        return estimate(0.95 if len(calls) == 1 else -2.0)

    monkeypatch.setattr(trainer, "_refine_call_discard", refine)
    evaluation = evaluate_call(decision)
    assert calls == [trainer.quiz.REFINE_SIMS] * 2
    assert evaluation.pass_ev == 1.0
    assert evaluation.option_evs == (0.95, -2.0)
    assert evaluation.best_index is None  # Cheap max would have chosen calling.
    assert evaluation.best_ev == evaluation.pass_ev
    assert evaluation.ranking_state == "marginal"
    assert evaluation.indistinguishable_indices == (None, 0)
    # Grading reuses the estimates already displayed.
    monkeypatch.setattr(evaluation.__class__, "_action_ev", lambda *_args: pytest.fail("duplicate refinement"))
    assert evaluation.verdict_for(0).verdict == "good"


def test_kong_table_refines_all_actions_and_keeps_missing_uncertainty_visible(monkeypatch):
    import taimahjong.trainer as trainer

    position = next(play_trainer(1)).position
    decision = TrainerKongDecision(position, (KongOption("concealed", 0, 3),))
    budgets = []

    def value(ev, sims):
        budgets.append(sims)
        return ev

    monkeypatch.setattr(trainer, "_kong_pass_ev", lambda _d, _seed, sims, *_args: value(2.0, sims))
    monkeypatch.setattr(trainer, "_kong_option_ev", lambda _d, _o, _seed, sims, *_args: value(1.0, sims))
    evaluation = evaluate_kong(decision)
    assert budgets == [trainer.quiz.REFINE_SIMS] * 2
    assert evaluation.pass_ev == evaluation.best_ev == 2.0
    assert evaluation.option_evs == (1.0,)
    assert evaluation.best_index is None
    assert evaluation.ranking_state == "uncertain"
    assert evaluation.indistinguishable_indices == (None, 0)


def test_trainer_position_preserves_discards_called_out_of_river():
    from taimahjong.danger import RiverEntry
    from taimahjong.selfplay import Player
    from taimahjong.tiles import parse_tiles
    from taimahjong.trainer import _trainer_position

    players = [Player("attack") for _ in range(4)]
    players[0].hand = list(parse_tiles("123m123p123s11122233z"))
    players[1].river = [RiverEntry(tile) for tile in (3, 4, 5, 6)]
    players[1].discards = 6
    position = _trainer_position(0, 0, players, 40, 7)
    opponent = next(opponent for opponent in position.opponents if opponent.seat == 1)
    assert opponent.discard_count == 6
    assert len(opponent.river) == 4
    assert opponent.view().lookup_turn == 7


# --- 過水 (#136) -------------------------------------------------------------

_WAIT_2S = 19  # the waiting hand below wins on 2s or 5s
_WAIT_5S = 22
_NEUTRAL = 8  # 9m: completes nothing and offers no call to anyone


def _furiten_game(monkeypatch, human_seat, draws, waiting_seats=None, rules=DEFAULT_RULES, declare=False):
    """A fixed deal: waiting seats hold a 2s/5s wait, bots discard what they draw.

    ``draws`` lists the live draws in turn order from the dealer (seat 0).
    The wall repeats tiles beyond four copies, so the declaration EV (which
    samples the unseen tiles) is replaced by a fixed answer.
    """
    from random import Random
    from types import SimpleNamespace

    import taimahjong.trainer as trainer
    from taimahjong.tiles import parse_tiles

    def tiles_of(text, minus=None):
        counts = list(parse_tiles(text))
        if minus is not None:
            counts[minus] -= 1
        return [index for index, copies in enumerate(counts) for _ in range(copies)]

    waiting = tiles_of("111m456789p234s55789s", minus=_WAIT_2S)
    scattered = tiles_of("147m147p147s1234567z")
    waiting_seats = {human_seat} if waiting_seats is None else waiting_seats
    hands = [waiting if seat in waiting_seats else scattered for seat in range(4)]
    live = [_NEUTRAL] * 20 + list(reversed(draws))

    def fixed_wall(_rng, tiles):
        dealt = [hands[seat][index] for index in range(16) for seat in range(4)]
        tiles[:] = live + [0] * 14 + list(reversed(dealt))

    monkeypatch.setattr(Random, "shuffle", fixed_wall)
    monkeypatch.setattr(trainer, "_choose_discard", lambda _seat, drawn, *_, **_kw: (drawn, False))
    monkeypatch.setattr(trainer, "_declaration_advice", lambda *_a, **_k: SimpleNamespace(should_declare=declare))
    return play_trainer(1, human_seat=human_seat, rules=rules)


def _skip_calls(game, item):
    while isinstance(item, (TrainerCallDecision, TrainerKongDecision)):
        item = game.send(None)
    return item


def test_passed_ron_blocks_the_same_tile_until_the_humans_own_discard(monkeypatch):
    # Seat 0 and seat 1 both discard 2s before the human (seat 2) moves; seat 3
    # discards 2s after the human's own discard.
    game = _furiten_game(monkeypatch, 2, [_WAIT_2S, _WAIT_2S, _NEUTRAL, _WAIT_2S])
    item = next(game)
    assert isinstance(item, TrainerWinDecision)
    assert (item.offered_tile, item.discarder) == (_WAIT_2S, 0)

    item = _skip_calls(game, game.send(False))
    # Seat 1's 2s is 過水: no win offered, the human goes on to draw and discard.
    assert isinstance(item, TrainerDecision)
    assert item.position.drawn_tile == _NEUTRAL

    item = _skip_calls(game, game.send(_NEUTRAL))
    assert isinstance(item, TrainerWinDecision), "own discard must lift 過水"
    assert item.discarder == 3
    outcome = game.send(True)
    assert isinstance(outcome, TrainerOutcome)
    assert outcome.outcome == "ron" and outcome.human_won and outcome.discarder == 3


def test_passed_ron_does_not_block_a_different_winning_tile(monkeypatch):
    game = _furiten_game(monkeypatch, 2, [_WAIT_2S, _WAIT_5S])
    item = next(game)
    assert isinstance(item, TrainerWinDecision)
    item = _skip_calls(game, game.send(False))
    assert isinstance(item, TrainerWinDecision)
    assert (item.offered_tile, item.discarder) == (_WAIT_5S, 1)


def test_passed_ron_goes_to_the_next_claimant(monkeypatch):
    # Seats 1 (human) and 2 both wait on 2s; nearest-claimant ron offers it to
    # the human first, and a pass hands the win to seat 2.
    assert DEFAULT_RULES.multi_ron == "nearest"
    game = _furiten_game(monkeypatch, 1, [_WAIT_2S], waiting_seats={1, 2})
    item = next(game)
    assert isinstance(item, TrainerWinDecision)
    outcome = game.send(False)
    assert isinstance(outcome, TrainerOutcome)
    assert outcome.outcome == "ron" and outcome.winner == 2 and not outcome.human_won


def test_win_choice_must_be_a_bool(monkeypatch):
    game = _furiten_game(monkeypatch, 2, [_WAIT_2S])
    assert isinstance(next(game), TrainerWinDecision)
    with pytest.raises(ValueError):
        game.send(None)


def test_migi_declared_human_wins_without_a_choice(monkeypatch):
    # Seat 0 discards 9m, the human (seat 1) draws and discards 9m and
    # declares; seat 2 then discards 2s.
    game = _furiten_game(monkeypatch, 1, [_NEUTRAL, _NEUTRAL, _WAIT_2S], declare=True)
    item = _skip_calls(game, next(game))
    assert isinstance(item, TrainerDecision)
    outcome = _skip_calls(game, game.send(_NEUTRAL))
    assert isinstance(outcome, TrainerOutcome), outcome
    assert outcome.outcome == "ron" and outcome.human_won and outcome.migi_declared
