"""taiwanese-nearest-v1 forces migi tsumogiri and resolves legal ron.

A foreign discard cannot establish a pass. Undeclared players can change
waits, and only their discards can be called away. Neither path is proof.
"""

from dataclasses import replace
import json
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient

from server import api
from taimahjong.analysis import DEFAULT_ANALYSIS_CONTEXT
from taimahjong.quiz import _position_from
from taimahjong.trainer import TrainerDecision
from taimahjong.trainer_evidence import TrainerPublicCapture, evidence_payload
from test_decision_evidence_contract import cases, observation, replay


# Physical matches include claimed and masked events. Only the visible subset
# may reach the screen. Proof ordinals cover every held tile in the observed seats.
# case: (same-tile discard ordinals, retained proof ordinals)
EVENTS = {
    "D01": ([2], [7]),
    "D02": ([6], [7]),
    "D03": ([10], [10]),
    "D04": ([7], [7, 10]),
    "D05": ([2], []),
    "D06": ([10], [10]),
    "D07": ([7], [7]),
    "D08": ([4], []),
    "E01": ([10, 15], [7, 10, 14, 15]),
    "E02": ([10, 15], [7, 15]),
    "E03": ([6, 13], [7, 10, 14, 15]),
    "E04": ([6], []),
}


def decision_at(case):
    cutoff = case["as_of"]["after_discards"]
    states = replay(case["replay"], cutoff)
    capture = TrainerPublicCapture()
    for before, after in zip(states, states[1:]):
        seat = before.current
        player = after.players[seat]
        old = before.players[seat]
        tile, = [t for t in range(34) if old.hand[t] > player.hand[t]]
        origin = "tsumogiri" if before.drawn_tile == tile else "tedashi"
        capture.discard(seat, tile, origin, player.discards, player.declared)
        if len(player.river) == len(old.river):
            capture.claimed()

    position = _position_from(observation(states[-1]), seed=0)
    seats = {row["seat"] for row in case["expected"]}
    position = replace(position, opponents=tuple(o for o in position.opponents if o.seat in seats))
    source = capture.snapshot()
    missing = case.get("observation_mask", {}).get("source_order_missing_seats", [])
    if missing:
        source = replace(source, source_order_missing_seats=tuple(missing))
    return TrainerDecision(position, source)


@pytest.mark.parametrize("case", cases(), ids=lambda case: case["id"])
def test_safe_evidence_snapshot(case, monkeypatch):
    item = decision_at(case)
    source = item.public_evidence
    cutoff = case["as_of"]["after_discards"]
    assert source.cutoff == cutoff
    matches, proofs = EVENTS[case["id"]]
    assert [e.event_id for e in source.events if e.tile == case["candidate"]] == matches
    projected = evidence_payload(source, item.position)
    session = api._TrainerSession(0, item.position.seat, 0, None, item, DEFAULT_ANALYSIS_CONTEXT)
    monkeypatch.setitem(api._SESSIONS, source.scope, session)
    response = TestClient(api.app).get(f"/api/trainer/{source.scope}")
    assert response.status_code == 200
    decision = response.json()["decision"]
    assert decision["public_evidence"] == projected
    assert projected["cutoff"] == cutoff
    missing = case.get("observation_mask", {}).get("source_order_missing_seats", [])
    assert projected["complete"] is (not missing)
    if missing:
        assert projected["complete_seats"] == [2, 3]
    assert [e["event_id"] for e in projected["events"]] == [
        e.event_id for e in source.events if e.seat not in missing
    ]
    assert [o["seat"] for o in projected["opponents"]] == [r["seat"] for r in case["expected"]]
    for opponent, label in zip(projected["opponents"], case["expected"], strict=True):
        seat = label["seat"]
        declaration = None if seat in missing else label["declaration_event"]
        assert opponent["declaration_event_id"] == declaration
        assert sorted(r["evidence"]["discard_event_id"] for r in opponent["candidates"]
                      if r["evidence"]) == [i for i in proofs if source.events[i - 1].seat == seat]
        proof = label["source"]
        candidate, = [r for r in opponent["candidates"] if r["tile"] == case["candidate"]]
        assert candidate == {
            "tile": case["candidate"],
            "status": "retained_post_declaration" if proof else "indeterminate",
            "evidence": None if not proof else {
                "scope": source.scope, "seat": seat, "tile": case["candidate"],
                "declaration_event_id": declaration, "cutoff": cutoff,
                "discard_event_id": proof["discard_event"],
                "discard_number": proof["discard_number"], "origin": proof["origin"],
            },
        }

    subprocess.run(
        ["node", Path(__file__).with_name("safe_evidence_ui.js")],
        input=json.dumps([case, decision, proofs]), text=True, check=True,
    )


def test_contradictory_post_migi_origin_cannot_prove_safety():
    item = decision_at(next(c for c in cases() if c["id"] == "D03"))
    opponent, = item.position.opponents
    river = (*opponent.river[:-1], replace(opponent.river[-1], origin="tedashi"))
    position = replace(item.position, opponents=(replace(opponent, river=river),))
    source = item.public_evidence
    events = tuple(replace(e, origin="tedashi") if e.event_id == 10 else e for e in source.events)
    payload = evidence_payload(replace(source, events=events), position)
    assert all(row["status"] == "indeterminate" for row in payload["opponents"][0]["candidates"])
