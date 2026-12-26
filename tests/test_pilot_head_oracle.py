"""Frozen clean-main oracle: not two paths through the new implementation.

Fixture inputs and original model checksum are in main_5f4f3ea_pilot.json.
Generated from `git archive 5f4f3ea taimahjong data/opponent-shanten.json`
in external scratch with only that archive on sys.path (no branch switching,
no function adapters). JSON SHA256 uses sorted keys and separators (',', ':').
World digests cover every dataclass field, including hidden hands, wall,
stratum and terminal seed. The ranking from archived main on Python 3.13
is frozen separately, with its digest retained to verify provenance.
The ranking was frozen again on 2026-12-24, when the owner corrected three tai
rules (平胡, 全求人, 門清自摸). With only those rules put back, that commit still
reproduced the original 5f4f3ea ranking exactly. The worlds never changed.
All ranking fields are checked except safe_inventory: #139 intentionally
changes that report. Only the three uncertainty floats may differ, because
Python 3.12 changed how sum() rounds: by up to four ULPs of the interval's
larger end, since an end near zero is what is left of two larger numbers.
The 801-world fixture exercises actual 800-stratum reuse, without rollouts.
"""
import hashlib
import json
import math
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import pytest

from taimahjong import ev
from taimahjong.danger import OpponentView, parse_river
from taimahjong.scoring import ScoringScheme
from taimahjong.tiles import parse_tiles

FIXTURE = json.loads((Path(__file__).parent / "fixtures/main_5f4f3ea_pilot.json").read_text())


def restore_ranking_tuples(record):
    # JSON stores these original dataclass tuples as arrays.
    for key in ("opponent_losses", "trial_values", "trial_strata", "principles"):
        if key in record:
            record[key] = tuple(record[key])
    return record


RANKING = json.loads(
    (Path(__file__).parent / "fixtures/main_5f4f3ea_pilot_ranking.json").read_text(),
    object_hook=restore_ranking_tuples,
)
UNCERTAINTY_FIELDS = {"standard_error", "ci95_low", "ci95_high"}


def interval_ulp(record):
    return math.ulp(max(abs(record["ci95_low"]), abs(record["ci95_high"])))


def assert_ranking_matches(actual, expected, path=(), ulp=None):
    assert type(actual) is type(expected), path
    if isinstance(expected, dict):
        assert actual.keys() == expected.keys(), path
        if type(expected.get("ci95_low")) is float:
            ulp = interval_ulp(expected)
        for key in expected:
            assert_ranking_matches(actual[key], expected[key], (*path, key), ulp)
    elif isinstance(expected, (list, tuple)):
        assert len(actual) == len(expected), path
        for index, (value, baseline) in enumerate(zip(actual, expected)):
            assert_ranking_matches(value, baseline, (*path, index), ulp)
    elif len(path) == 2 and path[-1] in UNCERTAINTY_FIELDS and type(expected) is float:
        assert math.isfinite(actual) and math.isfinite(expected), path
        assert abs(actual - expected) <= 4 * ulp, (path, actual, expected)
    elif type(expected) is float:
        assert actual.hex() == expected.hex(), path
    else:
        assert actual == expected, path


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
    assert digest(RANKING) == FIXTURE["ranking_sha256"]
    assert_ranking_matches(ranking, RANKING)


@pytest.mark.parametrize("field", sorted(UNCERTAINTY_FIELDS))
def test_ranking_oracle_accepts_four_ulps_but_rejects_five(field):
    ranking = deepcopy(RANKING)
    ulp = interval_ulp(RANKING[0])
    ranking[0][field] = RANKING[0][field] + 4 * ulp
    assert_ranking_matches(ranking, RANKING)
    ranking[0][field] = RANKING[0][field] + 5 * ulp
    with pytest.raises(AssertionError, match=field):
        assert_ranking_matches(ranking, RANKING)


@pytest.mark.parametrize(("field", "replacement"), [
    ("net_ev", math.nextafter(RANKING[0]["net_ev"], math.inf)),
    ("is_fold", 0),  # Numerically equal to False, but the type matters.
    ("trial_values", (1.0, *RANKING[0]["trial_values"][1:])),
    ("trial_strata", RANKING[0]["trial_strata"][::-1]),
    ("standard_error", math.inf),
    ("ci95_low", math.nan),
])
def test_ranking_oracle_rejects_field_drift(field, replacement):
    ranking = deepcopy(RANKING)
    ranking[0][field] = replacement
    with pytest.raises(AssertionError, match=field):
        assert_ranking_matches(ranking, RANKING)


@pytest.mark.parametrize("ranking", [RANKING[1:], RANKING[::-1]], ids=["missing", "reordered"])
def test_ranking_oracle_rejects_record_drift(ranking):
    with pytest.raises(AssertionError):
        assert_ranking_matches(ranking, RANKING)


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
