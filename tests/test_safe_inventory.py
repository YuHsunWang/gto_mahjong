"""Declared-river evidence, not zero estimated loss, defines inventory."""

import pytest
from fastapi.testclient import TestClient

from server import api
from taimahjong import ev
from taimahjong.danger import OpponentView, parse_river
from taimahjong.tiles import parse_tiles

HAND = parse_tiles("123m123p123s11122233z")


def inventory_cases():
    first = OpponentView(parse_river("9m12m"), [], 0)
    second = OpponentView(parse_river("9p23m"), [], 0)
    return [(), (OpponentView(parse_river("9m12m"), [], None),),
            (first,), (first, second)]


def visible_for(opponents):
    counts = [0] * 34
    for opponent in opponents:
        for discard in opponent.river:
            counts[discard.tile] += 1
    return tuple(counts)


@pytest.mark.parametrize("opponents,expected", list(zip(inventory_cases(), [(), (), (0, 1), (1,)])))
def test_inventory_requires_evidence_for_every_declared_opponent(opponents, expected):
    rows = ev.ev_rank(HAND, opponents, visible_for(opponents), turns=1, sims=2, seed=17)
    fold = next(row for row in rows if row.is_fold)
    assert fold.action_plan is not None
    assert fold.action_plan.safe_inventory == expected
    assert all(HAND[tile] for tile in fold.action_plan.safe_inventory)


@pytest.mark.parametrize("opponents,expected", [
    ([], []),
    ([{"river": "9m12m", "declared_at": 0}], [0, 1]),
    ([{"river": "9m12m", "declared_at": 0},
      {"river": "9p23m", "declared_at": 0}], [1]),
])
def test_analysis_api_serializes_evidence_inventory(opponents, expected):
    response = TestClient(api.app).post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z", "opponents": opponents,
        "turns": 1, "sims": 2, "seed": 17,
    })
    assert response.status_code == 200, response.text
    fold = next(row for row in response.json()["entries"] if row["is_fold"])
    assert fold["action_plan"]["safe_inventory"] == expected


@pytest.mark.parametrize("river,expected", [
    ("1m9p9m", (8,)),  # held 1m before declaration: only later 9m qualifies
    ("9m1m9p", (17,)),  # held 1m at declaration: only later 9p qualifies
    ("9m9p1m", (0,)),  # held 1m after declaration qualifies
])
@pytest.mark.parametrize("mixed", [False, True], ids=["declared-only", "mixed-table"])
def test_held_tiles_require_strictly_post_declaration_evidence(river, expected, mixed):
    hand_text = "129m129p123s11122233z"
    hand = parse_tiles(hand_text)
    views = [OpponentView([*parse_river(river)], [], 1)]
    sources = [{"river": river, "declared_at": 1}]
    if mixed:
        # This undeclared seat has none of the declared seat's safe tiles.
        # Its lack of evidence must not erase the declared-seat inventory.
        views.append(OpponentView([*parse_river("2m3m")], [], None))
        sources.append({"river": "2m3m"})
    visible = visible_for(views)
    assert sum(hand) == 17
    assert all(h + v <= 4 for h, v in zip(hand, visible))
    assert hand[0] and hand[8] and hand[17]  # actually hold pre/at/post tiles
    rows = ev.ev_rank(hand, views, visible, turns=0, sims=1, seed=17)
    fold = next(row for row in rows if row.is_fold)
    assert fold.action_plan is not None
    assert fold.action_plan.safe_inventory == expected

    response = TestClient(api.app).post("/api/ev/rank", json={
        "hand": hand_text, "opponents": sources,
        "turns": 0, "wall_remaining": 0, "sims": 1, "seed": 17,
    })
    assert response.status_code == 200, response.text
    fold_payload = next(row for row in response.json()["entries"] if row["is_fold"])
    assert fold_payload["action_plan"]["safe_inventory"] == list(expected)
