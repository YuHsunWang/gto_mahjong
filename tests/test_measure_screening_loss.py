from types import SimpleNamespace

import pytest

from scripts import measure_screening_loss as measurement
from taimahjong.ev import PILOT_SEED_STRIDE


def row(tile, values):
    return SimpleNamespace(discard=tile, trial_values=values, trial_strata=(0, 1, 0, 1))


def test_reference_nominates_before_confirmation_and_retains_near_ties():
    r = measurement.nominate({2: 1, 1: 0}, {3: 1, 1: .95, 2: .7})
    assert r["near"]["rate"] == .5
    assert r["top"]["3"]["hits"] == 2
    assert r["pairs"] == {"screen": [3, 1], "rank": [1, 2], "total": [3, 2]}
    gap = measurement.gap(row(3, [0, 2, 0, 2]), row(1, [2, 2, 2, 2]))
    assert gap["mean"] == -1
    assert gap["clusters"] == 2
    assert gap["ci95"] == pytest.approx((-2.959964, .959964))


def test_unseen_difference_is_not_evidence_of_small_loss():
    push = {t: row(t, [0] * 4) for t in range(3)}
    bounds = measurement.loss_bounds(push, {1: 0})
    assert bounds["screen"]["status"] == "unresolved"
    assert bounds["screen"]["low"] == 0
    assert bounds["rank"]["high"] == 0
    assert measurement.loss_bounds(push, push)["screen"]["high"] == 0


def test_bounds_separate_screening_and_ranking():
    push = {t: row(t, [t, t + t / 100] * 2) for t in range(3)}
    bounds = measurement.loss_bounds(push, {0: 2, 1: 1})
    for k, expected in (("screen", 1), ("rank", 1), ("total", 2)):
        assert bounds[k]["status"] == "material"
        assert bounds[k]["low"] < expected < bounds[k]["high"]


def test_seed_domains_include_pilots():
    seeds = []
    for mode in ("timing", "smoke", "development", "held-out"):
        for i in range(1 if mode == "smoke" else 6):
            for phase, (_, seed) in measurement.plan(mode, i).items():
                seeds.append(seed)
                if phase == "selection":
                    seeds.append(seed ^ PILOT_SEED_STRIDE)
    assert len(set(seeds)) == len(seeds)


def test_resume_skips_completed_phases(tmp_path, monkeypatch):
    calls = []

    def evaluate(case, model, phase, sims, seed, record):
        calls.append(phase)
        if len(calls) == 2:
            raise InterruptedError
        record[phase] = dict(seed=seed, sims=sims, seconds=0, scores=[])

    monkeypatch.setattr(measurement, "frozen_model", lambda: None)
    monkeypatch.setattr(measurement, "evaluate", evaluate)
    monkeypatch.setattr("sys.argv", ["measure", "smoke", str(tmp_path)])
    with pytest.raises(InterruptedError):
        measurement.main()
    measurement.main()
    assert calls == ["selection", "reference", "reference", "confirmation"]
