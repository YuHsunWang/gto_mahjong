"""Frozen clean-main oracle: not two paths through the new implementation.

Fixture inputs and original model checksum are in main_5f4f3ea_pilot.json.
Generated from `git archive 5f4f3ea taimahjong data/opponent-shanten.json`
in external scratch with only that archive on sys.path (no branch switching,
no function adapters). JSON SHA256 uses sorted keys and separators (',', ':').
World digests cover every dataclass field, including hidden hands, wall,
stratum and terminal seed. Ranking digest covers every field including trial
values/strata, except safe_inventory: #139 intentionally changes that report.
The 801-world fixture exercises actual 800-stratum reuse, without rollouts.
"""
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from taimahjong import ev
from taimahjong.danger import OpponentView, parse_river
from taimahjong.scoring import ScoringScheme
from taimahjong.tiles import parse_tiles

FIXTURE = json.loads((Path(__file__).parent / "fixtures/main_5f4f3ea_pilot.json").read_text())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def oracle_state():
    inputs = FIXTURE["inputs"]
    hand = parse_tiles(inputs["hand"])
    river = parse_river(inputs["river"])
    views = (OpponentView([*river], [], inputs["declared_at"]),)
    seen = [0] * 34
    for entry in river:
        seen[entry.tile] += 1
    return hand, views, tuple(seen)


def test_sims40_ranking_matches_original_head_oracle():
    inputs = FIXTURE["inputs"]
    hand, views, seen = oracle_state()
    assert FIXTURE["source_commit"] == "5f4f3ea0b6067d88a86b31ec027385d4e19f043d"
    model = Path(ev.__file__).resolve().parent.parent / "data/opponent-shanten.json"
    assert hashlib.sha256(model.read_bytes()).hexdigest() == FIXTURE["model_sha256"]
    rows = ev.ev_rank(hand, views, seen, turns=inputs["turns"], sims=inputs["sims"],
                      seed=inputs["seed"], top_k=inputs["top_k"],
                      exhaustive=inputs["exhaustive"],
                      scheme=ScoringScheme(inputs["base_units"], inputs["tai_units"]))
    assert [dict(discard=r.discard, is_fold=r.is_fold, net_ev=r.net_ev,
                 sample_count=r.sample_count) for r in rows] == FIXTURE["ranking_summary"]
    ranking = []
    for row in rows:
        value = asdict(row)
        if value["action_plan"] is not None:
            del value["action_plan"]["safe_inventory"]
        ranking.append(value)
    assert digest(ranking) == FIXTURE["ranking_sha256"]


@pytest.mark.parametrize("oracle", FIXTURE["worlds"], ids=lambda o: f'{o["phase"]}-{o["sims"]}')
def test_worlds_and_pilot_prefix_match_original_head_oracle(monkeypatch, oracle):
    hand, views, seen = oracle_state()
    args = (hand, seen, views, FIXTURE["inputs"]["turns"], None,
            oracle["seed"], oracle["sims"], None)
    full = ev._production_worlds(*args)
    data = [asdict(world) for world in full[0]]
    assert digest(data) == oracle["full_sha256"]
    assert digest(data[0]) == oracle["first_sha256"]
    assert digest(data[-1]) == oracle["last_sha256"]
    assert json.loads(json.dumps(full[1:])) == oracle["seats"]
    assert full[0][-1].hidden_stratum == oracle["last_hidden_stratum"]
    if oracle["sims"] == 801:
        assert ev.PRODUCTION_HIDDEN_WORLD_STRATA == 800
        assert [w.hidden_stratum for w in full[0]] == list(range(800)) + [0]
        assert full[0][800].players == full[0][0].players
        assert full[0][800].wall == full[0][0].wall
        assert full[0][800].terminal_seed != full[0][0].terminal_seed

    original = ev._sample_production_world
    sampled = []

    def record(*args, **kwargs):
        sampled.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(ev, "_sample_production_world", record)
    limited = ev._production_worlds(*args, trial_limit=24)
    assert len(sampled) == len(limited[0]) == 24
    assert digest([asdict(world) for world in limited[0]]) == oracle["prefix24_sha256"]
    assert limited[1:] == full[1:]
