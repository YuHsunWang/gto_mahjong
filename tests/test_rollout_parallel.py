"""Forked rollout workers must return exactly what the serial loop returns."""

import os
import signal
from pathlib import Path

import pytest

from taimahjong import quiz, rollout_parallel
from taimahjong.analysis import AnalysisContext, CalibrationProvider
from taimahjong.config import DEFAULT_GAME_CONFIG
from taimahjong.ev import evaluate_pass


pytestmark = pytest.mark.timeout(120)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def parallel(monkeypatch):
    """Turn on four workers for one test; the module default stays serial."""
    monkeypatch.setattr(rollout_parallel, "_workers", 4)
    monkeypatch.setattr(rollout_parallel, "MIN_PARALLEL_CALLS", 8)


@pytest.fixture(scope="module")
def context():
    calibration = CalibrationProvider(ROOT / "data" / "calibration.json").load()
    assert calibration.calibration is not None
    return AnalysisContext(DEFAULT_GAME_CONFIG, calibration)


def test_parallel_calls_run_in_workers_and_keep_order(parallel):
    calls = [lambda index=index: (index, os.getpid()) for index in range(40)]
    results = rollout_parallel.run_calls(calls)
    assert [index for index, _ in results] == list(range(40))
    assert {pid for _, pid in results} - {os.getpid()}, "nothing ran in a worker"


def test_a_worker_never_forks_again(parallel):
    calls = [rollout_parallel.workers for _ in range(16)]
    assert rollout_parallel.run_calls(calls) == [1] * 16


def test_a_concurrent_batch_runs_serially(parallel):
    # Another thread holds the parallel slot: this batch must not wait or fork.
    with rollout_parallel._lock:
        results = rollout_parallel.run_calls([os.getpid for _ in range(16)])
    assert results == [os.getpid()] * 16


def test_the_default_is_serial():
    assert rollout_parallel.workers() == 1
    assert rollout_parallel.run_calls([os.getpid for _ in range(64)]) == [os.getpid()] * 64


def _count_forks(monkeypatch):
    forks = []
    real = rollout_parallel.multiprocessing.get_context

    def spy(method):
        forks.append(method)
        return real(method)

    monkeypatch.setattr(rollout_parallel.multiprocessing, "get_context", spy)
    return forks


def _ranking(position, analysis):
    quiz._display_rank_cached.cache_clear()
    return quiz._full_rank(position, analysis=analysis)


def test_parallel_ranking_equals_serial_ranking(monkeypatch, context):
    # Production pilot, survivor and fold phases with calibrated RON claims.
    monkeypatch.setattr(quiz, "REFINE_SIMS", 40)
    position = quiz.generate_position(7, context)
    serial = _ranking(position, context)
    monkeypatch.setattr(rollout_parallel, "_workers", 4)
    forks = _count_forks(monkeypatch)
    parallel = _ranking(position, context)
    # Every batch forks its workers anew, so the fold shares the survivors' batch.
    assert len(forks) == 2, "expected one batch for the pilot and one for the rest"
    quiz._display_rank_cached.cache_clear()
    assert parallel == serial
    assert [entry.net_ev for entry in parallel] == [entry.net_ev for entry in serial]


def test_parallel_pass_value_equals_serial(monkeypatch, context):
    # evaluate_pass is called without declared melds, so the seed must deal a
    # meld-free hand; seed 15 does once declined calls keep their turn order.
    position = quiz.generate_position(15, context)
    assert not position.own_melds and not position.own_kongs
    hand = list(position.hand)
    hand[position.drawn_tile] -= 1
    kwargs = dict(
        opponents=[opponent.view() for opponent in position.opponents],
        visible=position.public_counts,
        turns=position.draws_remaining,
        sims=48,
        seed=5,
        calibration=context.calibration.calibration,
    )
    serial = evaluate_pass(tuple(hand), **kwargs)
    monkeypatch.setattr(rollout_parallel, "_workers", 4)
    forks = _count_forks(monkeypatch)
    assert evaluate_pass(tuple(hand), **kwargs) == serial
    assert forks == ["fork"]


def test_workers_do_not_inherit_the_servers_signal_handlers(monkeypatch):
    # uvicorn handles SIGTERM itself. A worker that inherits that handler
    # survives the pool's terminate(), and grading then never returns.
    monkeypatch.setattr(rollout_parallel, "_workers", 2)
    previous = signal.signal(signal.SIGTERM, lambda *_: None)
    try:
        calls = [lambda: (os.getpid(), signal.getsignal(signal.SIGTERM) == signal.SIG_DFL)] * 64
        results = rollout_parallel.run_calls(calls)
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert all(pid != os.getpid() for pid, _ in results), "the calls must run in workers"
    assert all(is_default for _, is_default in results)


def test_an_open_kong_runs_in_parallel_and_equals_serial(monkeypatch, context):
    """A worker takes whole replacement tiles: neither they nor one tile's trials
    make a batch of MIN_PARALLEL_CALLS, so the default would run them serially."""
    from test_trainer import _open_kong_offer

    from taimahjong import trainer

    decision = _open_kong_offer()
    tables = context.calibration
    args = (decision, decision.options[0], 41, 60, context.game.scheme, tables.calibration, tables.opponent_shanten)
    serial = trainer._open_kong_estimate(*args)
    monkeypatch.setattr(rollout_parallel, "_workers", 4)
    monkeypatch.setattr(rollout_parallel, "MIN_PARALLEL_CALLS", 100)  # more than all tiles
    forks = _count_forks(monkeypatch)
    assert trainer._open_kong_estimate(*args) == serial
    assert len(forks) == 1
