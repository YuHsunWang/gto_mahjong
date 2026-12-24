"""Pilot materialization is bounded without resampling its hidden strata."""

import pytest
from typing import Any

from taimahjong import ev
from taimahjong.ev_benchmark import benchmark_corpus
from taimahjong.reference_ev import standard_small_wall_state
from taimahjong.selfplay import Player
from taimahjong.tiles import parse_tiles

HAND = parse_tiles("123m123p123s11122233z")


def injected_kwargs(wall_size) -> tuple[tuple[int, ...], dict[str, Any]]:
    state = standard_small_wall_state(wall=())
    available = [tile for tile in range(34)
                 for _ in range(4 - sum(player.hand[tile] for player in state.players))]
    wall = tuple(available[:wall_size])
    players = tuple(Player("attack", list(player.hand), declared_at=player.declared_at)
                    for player in state.players)
    return state.players[state.acting_seat].hand, dict(rollout_players=players, rollout_wall=wall,
                acting_seat=state.acting_seat, next_seat=state.next_seat,
                dealer_streak=state.dealer_streak)


@pytest.mark.parametrize("sims", [1, 8, 24, 25, 32, 40, 400])
def test_production_materializes_only_pilot_budget(monkeypatch, sims):
    original = ev._production_worlds
    sizes = []

    def record(*args, **kwargs):
        result = original(*args, **kwargs)
        sizes.append(len(result[0]))
        return result

    monkeypatch.setattr(ev, "_production_worlds", record)
    ev.ev_rank(HAND, (), (0,) * 34, turns=0, sims=sims, seed=17)
    assert sizes == [sims, min(sims, 24)]


def test_pilot_samples_only_hidden_worlds_used_by_its_prefix(monkeypatch):
    original = ev._sample_production_world
    sampled = []

    def record(*args, **kwargs):
        sampled.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(ev, "_sample_production_world", record)
    ev._production_worlds(HAND, (0,) * 34, (), 1, None, 17,
                          400, None, trial_limit=24)
    assert len(sampled) == 24


@pytest.mark.parametrize("wall_size", [0, 2, 5])
def test_injected_worlds_materialize_only_pilot_budget(monkeypatch, wall_size):
    original = ev._TrialWorld
    built = []

    def record(*args, **kwargs):
        world = original(*args, **kwargs)
        built.append(world)
        return world

    monkeypatch.setattr(ev, "_TrialWorld", record)
    hand, kwargs = injected_kwargs(wall_size)
    ev.ev_rank(hand, (), (0,) * 34, turns=0, sims=40, seed=17, **kwargs)
    assert len(built) == 40 + 24
    pilot = built[40:]
    built.clear()
    ev.ev_rank(hand, (), (0,) * 34, turns=0, sims=40,
               seed=17 ^ ev.PILOT_SEED_STRIDE, exhaustive=True, **kwargs)
    assert len(built) == 40
    assert pilot == built[:24]  # ordered walls and terminal-seed streams


@pytest.mark.parametrize("sims", [1, 24, 25, 40, 400])
def test_limited_worlds_match_original_prefix_and_strata(sims):
    # Use a declared opponent as well as the ordinary unknown seats. Keeping
    # sims as the design budget is essential: at 40 trials the old pilot
    # used 40 quantile strata, not 24, before drawing terminal seeds.
    case = benchmark_corpus()[1]
    args = (case.hand, case.visible, case.opponents, 1, None,
            case.seed ^ ev.PILOT_SEED_STRIDE, sims, None)
    full = ev._production_worlds(*args)
    limited = ev._production_worlds(*args, trial_limit=min(sims, 24))
    assert limited[0] == full[0][:min(sims, 24)]
    assert limited[1:] == full[1:]


@pytest.mark.parametrize("exhaustive,target", [(True, None), (False, 0)])
def test_full_and_targeted_modes_do_not_build_pilot(monkeypatch, exhaustive, target):
    original = ev._production_worlds
    sizes = []

    def record(*args, **kwargs):
        result = original(*args, **kwargs)
        sizes.append(len(result[0]))
        return result

    monkeypatch.setattr(ev, "_production_worlds", record)
    ev.ev_rank(HAND, (), (0,) * 34, turns=0, sims=25, seed=17,
               exhaustive=exhaustive, _target_discard=target)
    assert sizes == [25]


@pytest.mark.parametrize("case", benchmark_corpus(), ids=lambda case: case.name)
def test_seeded_ranking_matches_legacy_materialization(monkeypatch, case):
    kwargs = dict(turns=1, sims=25, seed=case.seed, scheme=case.scheme)
    current = ev.ev_rank(case.hand, case.opponents, case.visible, **kwargs)
    original = ev._production_worlds

    def legacy(*args, **options):
        options.pop("trial_limit", None)
        return original(*args, **options)

    monkeypatch.setattr(ev, "_production_worlds", legacy)
    assert ev.ev_rank(case.hand, case.opponents, case.visible, **kwargs) == current
