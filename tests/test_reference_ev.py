"""MJ-006 exact small-wall outcome and payment oracle."""

from dataclasses import replace
from fractions import Fraction
from itertools import permutations

import pytest
import score_oracle as oracle

from taimahjong.config import DEFAULT_RULES
from taimahjong.reference_ev import (
    OUTCOME_KINDS,
    _policy_discard,
    compare_small_wall,
    shared_wait_state,
    small_wall_cases,
    compare_reference_corpus,
    corpus_gate,
    evaluate_candidate,
    representative_reference_cases,
    standard_small_wall_state,
    terminal_payment,
)
from taimahjong.scoring import SCHEME_3_1, SCHEME_5_2
from taimahjong.shanten import shanten
from taimahjong.tiles import parse_tiles


@pytest.fixture(scope="module")
def corpus_comparison():
    return compare_reference_corpus(representative_reference_cases())


def test_exact_small_wall_probabilities_sum_to_one_and_cover_outcomes():
    state = standard_small_wall_state()
    evaluations = [
        evaluate_candidate(state, discard)
        for discard in state.legal_discards
    ]

    assert all(sum(item.probability for item in result.outcomes) == Fraction(1) for result in evaluations)
    observed = {
        item.outcome.kind
        for result in evaluations
        for item in result.outcomes
    }
    assert observed <= OUTCOME_KINDS
    assert {"self_tsumo", "self_ron", "opponent_ron", "opponent_tsumo", "draw"} <= observed


@pytest.mark.parametrize("scheme", [SCHEME_3_1, SCHEME_5_2])
@pytest.mark.parametrize(
    ("kind", "winner", "discarder"),
    [
        ("self_tsumo", 0, None),
        ("self_ron", 0, 2),
        ("opponent_ron", 2, 0),
        ("opponent_tsumo", 3, None),
        ("draw", None, None),
    ],
)
def test_every_terminal_payment_conserves_four_players(kind, winner, discarder, scheme):
    state = standard_small_wall_state()
    payment = terminal_payment(state, kind, winner, discarder, scheme)

    assert len(payment.deltas) == 4
    assert sum(payment.deltas) == 0
    if kind == "draw":
        assert payment.deltas == (0, 0, 0, 0)


# Scheme 3-1: base 3 plus one unit per tai.
HAND_PAYMENTS = {
    # No winner after the last 7m. No transfers.
    "Draw": {"9s": (0, 0, 0, 0)},
    # Each 6z ron: 3 + closed 1 + single wait 1 + seat wind 1
    # + dealer payer 1. The opening discard has no last-draw bonus.
    "Nearest": {"6z": (-7, 7, 0, 0)},
    "All": {"6z": (-14, 7, 7, 0)},
    "Dealer": {
        # Each pays 3 + closed 1 + self-draw 1 + closed self-draw bonus 1
        # + last draw 1 + dealer winner 1.
        "1m": (24, -8, -8, -8),
        # Seat 3 throws 1m in three of six orders. Closed 1 + flat hand 2
        # (waits 1m/4m/7m) + dealer 1 + base 3 = 7. Other orders draw.
        "2p": (Fraction(7, 2), 0, 0, Fraction(-7, 2)),
    },
    # Same last closed self-draw without dealer tai: 3 + 3 + 1 = 7.
    # Only seat 0 adds 1 + 2 * 2 = 5 for the dealer and two repeats.
    "Streak": {"1m": (-12, 26, -7, -7)},
}


def independent_payments(case, rules, discard):
    state = case.state
    seats = [oracle.Seat(p.hand, declared=p.declared_at is not None) for p in state.players]
    if rules.multi_ron == "all":
        # oracle.play stops at the nearest winner. On this empty wall only
        # the opening discard can win, so score each claimant separately.
        assert not state.wall and state.acting_seat == 0
        total = [0] * 4
        for seat in (1, 2, 3):
            hand = list(seats[seat].hand)
            hand[discard] += 1
            if oracle.wins(hand, 5):
                payment = oracle.payoff(seats, seat, hand, discard, "ron", 0, state.dealer_streak, 3, 1, False)
                total = [x + y for x, y in zip(total, payment)]
        return tuple(total)

    orders = set(permutations(state.wall))
    payments = [
        oracle.play(seats, order, state.acting_seat, state.next_seat, discard,
                    _policy_discard, state.dealer_streak, 3, 1)
        for order in orders
    ]
    if case.name == "Dealer" and discard == parse_tiles("2p").index(1):
        assert len(orders) == 6
        assert payments.count([7, 0, 0, -7]) == payments.count([0] * 4) == 3
    return tuple(Fraction(sum(column), len(orders)) for column in zip(*payments))


@pytest.mark.parametrize("case,rules", [
    pytest.param(case, rules, id=case.name) for case, rules in small_wall_cases()
])
def test_small_wall_exact(case, rules):
    state = case.state
    assert state.scheme == SCHEME_3_1
    assert len(state.wall) <= 4
    rows = compare_small_wall(case, rules)
    by_tile = {row.evaluation.discard: row for row in rows}
    assert len(rows) == len(by_tile)
    assert set(by_tile) == set(state.legal_discards)
    for tile, row in by_tile.items():
        result = row.evaluation
        assert sum(item.probability for item in result.outcomes) == Fraction(1)
        for item in result.outcomes:
            assert isinstance(item.probability, Fraction) and item.probability > 0
            assert len(item.outcome.payment.deltas) == 4
            assert sum(item.outcome.payment.deltas) == 0
        assert row.exact == independent_payments(case, rules, tile)
        assert row.engine == pytest.approx(row.exact, abs=1e-9, rel=0)
        assert result.actor_ev == row.exact[state.acting_seat]
        assert row.net_ev == pytest.approx(result.actor_ev, abs=1e-9, rel=0)
    for label, expected in HAND_PAYMENTS[case.name].items():
        assert by_tile[parse_tiles(label).index(1)].exact == expected


def test_oracle_multi_ron_policy_changes_terminal_and_conserves_payments():
    state = shared_wait_state()
    all_rules = replace(DEFAULT_RULES, rules_id="taiwanese-multi-ron-v1", multi_ron="all")
    discard = parse_tiles("6z").index(1)
    nearest = evaluate_candidate(state, discard, DEFAULT_RULES)
    multi = evaluate_candidate(state, discard, all_rules)
    nearest_outcome = nearest.outcomes[0].outcome
    multi_outcome = multi.outcomes[0].outcome

    assert nearest_outcome.ron_winners == (1,)
    assert multi_outcome.ron_winners == (1, 2)
    assert sum(nearest_outcome.payment.deltas) == 0
    assert sum(multi_outcome.payment.deltas) == 0
    assert nearest_outcome.payment.deltas[2] == 0
    assert multi_outcome.payment.deltas[1] > 0
    assert multi_outcome.payment.deltas[2] > 0
    assert multi_outcome.payment.deltas[0] < nearest_outcome.payment.deltas[0]


def test_reference_corpus_is_stratified_and_branch_dominant():
    cases = representative_reference_cases()
    probabilistic_cases = 0
    observed_kinds = set()

    assert len(cases) == 26
    assert {case.strata.actor_role for case in cases} == {"dealer", "nondealer"}
    assert {case.strata.dealer_streak for case in cases} == {0, 2}
    assert {case.strata.scheme for case in cases} == {"3-1", "5-2"}
    assert {case.strata.wall_depth for case in cases} == {
        "shallow-1", "short-2", "medium-3", "deep-4",
    }
    assert {case.strata.hand_state for case in cases} == {
        "tenpai", "1-shanten", "2-shanten",
    }
    assert {case.strata.threat_level for case in cases} == {
        "none", "one", "multiple",
    }
    assert {case.strata.branch_character for case in cases} == {
        "draw", "deal-in", "actor-tsumo", "self-ron", "opponent-ron",
        "opponent-tsumo",
    }
    for case in cases:
        actor = case.state.players[case.state.acting_seat]
        assert shanten(actor.hand) == {
            "tenpai": 0,
            "1-shanten": 1,
            "2-shanten": 2,
        }[case.strata.hand_state]
        evaluations = [
            evaluate_candidate(case.state, discard)
            for discard in case.state.legal_discards
        ]
        exact_best = max(
            evaluations,
            key=lambda result: (result.actor_ev, -result.discard),
        )
        kind_probabilities = {
            kind: sum(
                outcome.probability
                for outcome in exact_best.outcomes
                if outcome.outcome.kind == kind
            )
            for kind in {outcome.outcome.kind for outcome in exact_best.outcomes}
        }
        expected_kind = {
            "draw": "draw",
            "deal-in": "opponent_ron",
            "actor-tsumo": "self_tsumo",
            "self-ron": "self_ron",
            "opponent-ron": "opponent_ron",
            "opponent-tsumo": "opponent_tsumo",
        }[case.strata.branch_character]
        observed_kinds.update(kind_probabilities)
        expected_probability = kind_probabilities[expected_kind]
        assert expected_probability == max(kind_probabilities.values())
        assert list(kind_probabilities.values()).count(expected_probability) == 1
        probabilistic_cases += len(kind_probabilities) > 1

    assert observed_kinds == OUTCOME_KINDS
    assert probabilistic_cases >= 8


def test_current_approximation_is_reported_against_reference_corpus(
    corpus_comparison,
):
    report = corpus_comparison

    assert report.cases == 26
    assert report.candidate_comparisons >= report.cases * 2
    assert report.mean_absolute_ev_error >= 0
    assert 0 <= report.top1_agreement <= 1
    assert report.ranking_pairs > 0
    assert 0 <= report.ranking_inversion_rate <= 1
    assert report.mean_top1_regret >= 0
    assert report.max_top1_regret >= report.mean_top1_regret
    assert -1 <= report.rank_correlation <= 1
    assert len(report.case_results) == report.cases
    assert all(result.top1_regret >= 0 for result in report.case_results)
    assert all(
        -1 <= result.rank_correlation <= 1
        for result in report.case_results
    )


def test_reference_corpus_gate_can_accept_a_conforming_comparison(
    corpus_comparison,
):
    conforming = replace(
        corpus_comparison,
        mean_absolute_ev_error=0.0,
        top1_agreement=1.0,
        ranking_inversion_rate=0.0,
        mean_top1_regret=0.0,
        max_top1_regret=0.0,
        rank_correlation=1.0,
    )

    assert corpus_gate(conforming).passed


@pytest.mark.parametrize("seed_offset", [0, 1000])
def test_production_ev_rank_passes_reference_corpus_gate(
    corpus_comparison,
    seed_offset,
):
    comparison = (
        corpus_comparison
        if seed_offset == 0
        else compare_reference_corpus(
            representative_reference_cases(),
            seed_offset=seed_offset,
        )
    )
    result = corpus_gate(comparison)

    assert result.passed, "; ".join(result.failures)


@pytest.mark.parametrize("menqing_three", [False, True])
@pytest.mark.parametrize("live_remaining", [1, 2])
def test_oracle_last_draw_payment_matches_rollout(menqing_three, live_remaining):
    from random import Random
    from taimahjong.reference_ev import _policy_discard
    from taimahjong.rollout import resolve_terminal
    from taimahjong.selfplay import Player

    state = standard_small_wall_state(wall=(32,))
    rules = replace(DEFAULT_RULES, menqing_self_draw_three=menqing_three)
    exact = (
        evaluate_candidate(state, 31, rules) if live_remaining == 1
        else evaluate_candidate(state, 31, rules, wall_remaining=live_remaining)
    )
    rollout = resolve_terminal(
        [Player("attack", list(p.hand)) for p in state.players],
        state.wall, state.acting_seat, state.next_seat, 31,
        _policy_discard, Random(1), rules=rules, wall_remaining=live_remaining,
    )
    outcome = exact.outcomes[0].outcome
    assert outcome.kind == rollout.kind == "opponent_tsumo"
    assert outcome.payment.deltas == rollout.deltas
    assert outcome.payment.value_units == rollout.value_units


@pytest.mark.parametrize("opening_live_draw", [False, True])
def test_oracle_opening_discard_source_matches_rollout(opening_live_draw):
    from random import Random
    from taimahjong.reference_ev import _policy_discard
    from taimahjong.rollout import resolve_terminal
    from taimahjong.selfplay import Player

    state = standard_small_wall_state(wall=())
    exact = evaluate_candidate(state, 32, opening_live_draw=opening_live_draw)
    rollout = resolve_terminal(
        [Player("attack", list(p.hand)) for p in state.players],
        state.wall, state.acting_seat, state.next_seat, 32,
        _policy_discard, Random(1), opening_live_draw=opening_live_draw,
    )
    assert exact.outcomes[0].outcome.payment.deltas == rollout.deltas


@pytest.mark.parametrize("live_remaining", [1, 2])
def test_oracle_last_draw_discard_ron_matches_rollout(live_remaining):
    from random import Random
    from taimahjong.reference_ev import _policy_discard
    from taimahjong.rollout import resolve_terminal
    from taimahjong.selfplay import Player

    state = replace(standard_small_wall_state(wall=(32,)), next_seat=2)
    exact = evaluate_candidate(state, 31, wall_remaining=live_remaining)
    rollout = resolve_terminal(
        [Player("attack", list(p.hand)) for p in state.players],
        state.wall, state.acting_seat, state.next_seat, 31,
        _policy_discard, Random(1), wall_remaining=live_remaining,
    )
    outcome = exact.outcomes[0].outcome
    assert outcome.kind == rollout.kind == "self_ron"
    assert outcome.payment.deltas == rollout.deltas
    assert outcome.payment.value_units == rollout.value_units
