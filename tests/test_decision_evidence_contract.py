"""Issue #142 corpus: real engine replays; no new production event model.

Labels are an independently written contract. Only the legacy supported subset
is checked against danger/API; indeterminate labels are NOT measured as passes
of a production evidence feature that does not yet exist.
"""

from collections import Counter
from copy import deepcopy
from dataclasses import fields
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server import api
from taimahjong.config import DEFAULT_GAME_CONFIG, DEFAULT_RULES
from taimahjong.danger import DeclaredMeld, RiverEntry, danger_score
from taimahjong.ev import ev_rank
from taimahjong.selfplay import (
    GameState, Player, _assert_conservation, _decision_snapshot, play_game,
)
from taimahjong.shanten import shanten
from taimahjong.tiles import format_tiles

CORPUS = Path(__file__).parent / "fixtures" / "decision_evidence_v1.json"
FROZEN_SHA256 = "7901ffff67327a1a269ec5b02f51b662ecad12343797fdf1ba6010a9253cd844"


def load_corpus():
    return json.loads(CORPUS.read_text())


class ReachedCutoff(Exception):
    """Stop an engine replay before the decision, not after its discard."""


def scripted_discard(snapshot):
    if snapshot.seat == 1 and snapshot.turn == 2:
        return 8, False
    tile = snapshot.drawn_tile
    if tile is None:
        tile = next(tile for tile, count in enumerate(snapshot.hand) if count)
    return tile, False


def replay(name, cutoff):
    """Use existing engine legality/claims/declarations; never mutate hooks."""
    fixture = load_corpus()["replays"][name]
    state = GameState(
        players=[Player("attack", hand=list(hand)) for hand in fixture["hands"]],
        wall=list(fixture["wall"]), dead=list(fixture["dead"]),
        current=fixture["initial_current"], drawn_tile=fixture["drawn_tile"],
        live_draw=True, needs_draw=True, any_call=False,
        actions=fixture["initial_actions"], events=[], kong_log=[],
        dealer_streak=0, seat_kong=("none",) * 4,
        config=DEFAULT_GAME_CONFIG, rules=DEFAULT_RULES, consume_calibration=False,
    )
    states = []

    def capture(borrowed):
        states.append(deepcopy(borrowed))
        if len(borrowed.events) == cutoff:
            raise ReachedCutoff

    with pytest.raises(ReachedCutoff):
        play_game(initial_state=state, state_hook=capture,
                  discard_policy=scripted_discard, consume_calibration=False)
    assert [len(s.events) for s in states] == list(range(cutoff + 1))
    return states


def observation(state):
    return _decision_snapshot(state.current, state.drawn_tile,
                              state.players, len(state.wall))


def discard_sources(states):
    """Test-only ordinal transcript. It is NOT available on production views."""
    sources = []
    for state in states[:-1]:
        snapshot = observation(state)
        tile = (state.drawn_tile if state.players[state.current].declared
                else scripted_discard(snapshot)[0])
        sources.append({
            "seat": state.current,
            "discard_number": state.players[state.current].discards + 1,
            "discard_event": len(state.events) + 1,
            "tile": tile,
            "origin": "tsumogiri" if tile == state.drawn_tile else "tedashi",
        })
    return sources


def cases():
    return load_corpus()["cases"]


@pytest.fixture(scope="module")
def histories():
    return {name: replay(name, 16) for name in load_corpus()["replays"]}


def test_fixture_contract_is_frozen():
    assert CORPUS.is_file(), "#142 requires a frozen replayable decision corpus"
    assert hashlib.sha256(CORPUS.read_bytes()).hexdigest() == FROZEN_SHA256
    corpus = load_corpus()
    assert len(corpus["cases"]) == 12
    assert Counter(c["split"] for c in cases()) == {"development": 8, "evaluation": 4}
    assert len({c["id"] for c in cases()}) == 12
    assert len({(c["replay"], c["as_of"]["after_discards"]) for c in cases()}) == 12
    assert corpus["base_commit"] == "78c8b2a071077546865d0658ab568cf6e9b57ff0"
    assert "not human validation" in corpus["validation"]


def test_snapshots_are_distinct_public_observations(histories):
    fingerprints = {
        repr(observation(histories[c["replay"]][c["as_of"]["after_discards"]]))
        for c in cases()
    }
    assert len(fingerprints) == 12


@pytest.mark.parametrize("case", cases(), ids=lambda c: c["id"])
def test_legal_replay_and_as_of_prefix(case, histories):
    cutoff = case["as_of"]["after_discards"]
    short = replay(case["replay"], cutoff)
    state = short[-1]
    assert state.current == case["as_of"]["pending_seat"]
    assert state.rules.rules_id == case["rules_id"]
    assert observation(state) == observation(histories[case["replay"]][cutoff])
    assert discard_sources(short) == discard_sources(histories[case["replay"]])[:cutoff]
    assert len(state.events) == cutoff
    assert state.players[state.current].hand[case["candidate"]] > 0
    for item in short:
        _assert_conservation(item.players, item.wall, item.dead)
        acting = item.players[item.current]
        assert shanten(acting.hand, len(acting.melds)) != -1
        for seat, player in enumerate(item.players):
            assert sum(player.hand) + 3 * len(player.melds) == 16 + (seat == item.current)
            if player.declared:
                assert not player.melds
                assert player.declared_at in (0, 1)
                # The pending drawn tile must be excluded for the acting seat.
                hand = list(player.hand)
                if seat == item.current:
                    hand[item.drawn_tile] -= 1
                assert shanten(hand) == 0
    if case.get("require_called_source"):
        called = [m for p in state.players for m in p.melds
                  if isinstance(m, DeclaredMeld) and m.called_tile == case["candidate"]]
        assert called
        assert any(m.called_from_seat == 3 and m.called_from_discard_number == 1
                   for m in called)
        assert all(e.tile != case["candidate"] for e in state.players[3].river)
    if "require_tedashi_seat" in case:
        assert RiverEntry(case["candidate"], "tedashi") in state.players[case["require_tedashi_seat"]].river


@pytest.mark.parametrize("case", cases(), ids=lambda c: c["id"])
def test_expected_per_opponent_evidence_and_provenance(case, histories):
    states = histories[case["replay"]][:case["as_of"]["after_discards"] + 1]
    snapshot = observation(states[-1])
    views = dict(snapshot.opponents)
    sources = discard_sources(states)
    assert len({r["seat"] for r in case["expected"]}) == len(case["expected"])
    post_hand = list(snapshot.hand)
    post_hand[case["candidate"]] -= 1
    missing = case.get("observation_mask", {}).get("source_order_missing_seats", [])
    for expected in case["expected"]:
        seat = expected["seat"]
        view = views[seat]
        declarations = [s for s in states if s.players[seat].declared]
        declaration_event = len(declarations[0].events) if declarations else None
        assert expected["declaration_event"] == declaration_event
        assert expected["status"] in ("evidence", "no_evidence", "indeterminate")
        if expected["status"] == "indeterminate":
            # These are desired abstention contracts, not production successes.
            assert expected["source"] is None
            if expected["reason"] == "source_order_missing":
                assert seat in missing
            else:
                foreign = case["foreign_source"]
                assert foreign["seat"] != seat
                assert foreign["discard_event"] > declaration_event
                assert any(all(s[k] == v for k, v in foreign.items()) for s in sources)
            continue
        result = danger_score(case["candidate"], view, snapshot.public_counts, post_hand)
        assert ("declared_safe" in result.modifiers) == (expected["status"] == "evidence")
        if expected["source"] is not None:
            source = expected["source"]
            assert source["seat"] == seat
            assert declaration_event < source["discard_event"] <= len(states[-1].events)
            assert {k: v for k, v in source.items() if k != "river_index"} in sources
            assert view.river[source["river_index"]] == RiverEntry(source["tile"], source["origin"])
            assert view.declared_at < source["river_index"]
        else:
            assert expected["status"] == "no_evidence"


@pytest.mark.parametrize("case", [c for c in cases() if c["expected_declared_inventory"] is not None], ids=lambda c: c["id"])
def test_retained_declared_intersection(case, histories):
    snapshot = observation(histories[case["replay"]][case["as_of"]["after_discards"]])
    seats = {r["seat"] for r in case["expected"]}
    views = [view for seat, view in snapshot.opponents if seat in seats]
    entries = ev_rank(snapshot.hand, views, snapshot.public_counts,
                      melds_declared=len(snapshot.melds), turns=0, sims=1, seed=17)
    fold = next(e for e in entries if e.is_fold)
    assert list(fold.action_plan.safe_inventory) == case["expected_declared_inventory"]


def test_future_evidence_is_a_real_leakage_trap(histories):
    replay_name = next(c["replay"] for c in cases() if c["id"] == "D04")
    before = observation(histories[replay_name][12])
    later = observation(histories[replay_name][16])
    assert before.seat == later.seat == 0
    for snapshot, expected in [(before, False), (later, True)]:
        post = list(snapshot.hand)
        post[2] -= 1
        result = danger_score(2, dict(snapshot.opponents)[1], snapshot.public_counts, post)
        assert ("declared_safe" in result.modifiers) is expected


@pytest.mark.parametrize("case", [c for c in cases() if c["replay"] != "calls" and not c.get("observation_mask")], ids=lambda c: c["id"])
def test_existing_api_preserves_snapshot_inventory_only(case, histories):
    snapshot = observation(histories[case["replay"]][case["as_of"]["after_discards"]])
    seats = {r["seat"] for r in case["expected"]}
    from taimahjong.danger import format_river
    opponents = [{"river": format_river(v.river), "declared_at": v.declared_at,
                  "discard_count": v.discard_count}
                 for seat, v in snapshot.opponents if seat in seats and v.river]
    # Unrepresented rivers remain visible, but cannot become opponent evidence.
    represented = [0] * 34
    for seat, view in snapshot.opponents:
        if seat in seats and view.river:
            for entry in view.river:
                represented[entry.tile] += 1
    extra = [n - represented[t] for t, n in enumerate(snapshot.public_counts)]
    response = TestClient(api.app).post("/api/ev/rank", json={
        "hand": format_tiles(snapshot.hand), "opponents": opponents,
        "visible": format_tiles(extra), "turns": 0, "wall_remaining": 0,
        "sims": 1, "seed": 17,
    })
    assert response.status_code == 200, response.text
    fold = next(e for e in response.json()["entries"] if e["is_fold"])
    assert fold["action_plan"]["safe_inventory"] == case["expected_declared_inventory"]


def test_source_order_mask_is_not_a_production_capability():
    # Guard the documented blocker: no global IDs, masks, or pass records exist
    # on the current entry/request contracts. Do not implement a guessed adapter.
    assert {f.name for f in fields(RiverEntry)} == {"tile", "origin"}
    assert "as_of" not in api.EvRankRequest.model_fields
    assert "source_order_missing" not in api.EvOpponentRequest.model_fields


@pytest.mark.parametrize("unsupported", [
    {"as_of": {"after_discards": 12, "pending_seat": 0}},
    {"opponents": [{"river": "9m1*m", "declared_at": 0,
                    "source_order_missing": True}]},
])
def test_current_api_does_not_silently_accept_unimplemented_evidence(unsupported):
    response = TestClient(api.app).post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z", "wall_remaining": 0,
        "sims": 1, **unsupported,
    })
    assert response.status_code == 422
    assert any(e["type"] == "extra_forbidden" for e in response.json()["detail"])


@pytest.mark.parametrize("case", cases(), ids=lambda c: c["id"])
def test_sources_match_observed_engine_transitions_and_label_reasons(case, histories):
    """Audit sources independently of re-invoking the scripted discard policy.

    The discarder cannot be the next acting seat, even after a call. Its hand
    delta therefore identifies the discarded tile without inferring the policy;
    the engine event and retained river/meld supply the remaining provenance.
    """
    history = histories[case["replay"]]
    observed = []
    for ordinal, (before, after) in enumerate(zip(history, history[1:]), 1):
        seat = before.current
        assert after.current != seat
        delta = [a - b for a, b in zip(before.players[seat].hand,
                                       after.players[seat].hand)]
        assert Counter(delta) == {0: 33, 1: 1}
        tile = delta.index(1)
        event = after.events[-1]
        assert event["seat"] == seat
        assert event["turn"] == before.players[seat].discards + 1
        assert after.players[seat].discards == event["turn"]
        origin = "tsumogiri" if tile == before.drawn_tile else "tedashi"
        source = {"seat": seat, "discard_number": event["turn"],
                  "discard_event": ordinal, "tile": tile, "origin": origin}
        observed.append(source)
        if len(after.players[seat].river) > len(before.players[seat].river):
            assert after.players[seat].river[-1] == RiverEntry(tile, origin)
        else:
            # A called-away tile must have a physical, exact meld source.
            assert any(isinstance(m, DeclaredMeld) and m.called_tile == tile
                       and m.called_from_seat == seat
                       and m.called_from_discard_number == event["turn"]
                       for p in after.players for m in p.melds)
    assert observed == discard_sources(history)

    cutoff = case["as_of"]["after_discards"]
    candidate = case["candidate"]
    observer = case["as_of"]["pending_seat"]
    for label in case["expected"]:
        seat = label["seat"]
        assert seat in range(4) and seat != observer
        declaration = label["declaration_event"]
        matches = [s for s in observed if s["seat"] == seat and s["tile"] == candidate]
        visible = [s for s in matches if s["discard_event"] <= cutoff]
        reason = label["reason"]
        if reason == "matching_discard_before_declaration":
            assert any(s["discard_event"] < declaration for s in visible)
        elif reason == "matching_discard_at_declaration":
            assert any(s["discard_event"] == declaration for s in visible)
        elif reason == "matching_discard_only_in_future":
            assert any(s["discard_event"] > cutoff for s in matches)
        elif reason.startswith("undeclared"):
            assert declaration is None
        if label["status"] == "evidence":
            assert label["source"]["tile"] == candidate
            assert {k: v for k, v in label["source"].items()
                    if k != "river_index"} in visible
        elif label["status"] == "no_evidence" and declaration is not None:
            assert not any(s["discard_event"] > declaration for s in visible)
