"""Trainer grading starts while the player thinks, and never changes a grade."""

import threading

import pytest
from fastapi.testclient import TestClient

from server import api
from taimahjong import quiz


pytestmark = pytest.mark.timeout(60)


def _clear_caches():
    for cache in (quiz._rank_cached, quiz._display_rank_cached, api._calibration_context):
        cache.cache_clear()


@pytest.fixture(autouse=True)
def small_budgets(monkeypatch):
    monkeypatch.setattr("taimahjong.quiz.EV_SIMS", 2)
    monkeypatch.setattr("taimahjong.quiz.REFINE_SIMS", 3)
    monkeypatch.setattr("taimahjong.quiz.ESCALATE_SIMS", 4)
    _clear_caches()
    yield
    _clear_caches()


def _wait(session_id):
    """Let the session's precompute finish so no job outlives the test."""
    future = api._SESSIONS[session_id].precompute
    if future is not None:
        future.result(timeout=30)
    if api._PRECOMPUTER is not None:  # also ends the extra comparison
        api._PRECOMPUTER.submit(lambda: None).result(timeout=30)


def _play(client, seed, decisions):
    """Play ``decisions`` steps (drawn tile, or pass) and return every feedback."""
    body = client.post("/api/trainer/new", json={"seed": seed}).json()
    feedback = []
    for _ in range(decisions):
        decision = body["decision"]
        if decision["type"] == "outcome":
            break
        move = {"step": body["step"], "action": decision["type"]}
        if decision["type"] == "discard":
            move["tile"] = decision["position"]["drawn_tile"]
        body = client.post(f"/api/trainer/{body['session_id']}/act", json=move).json()
        feedback.append(body["feedback"])
    _wait(body["session_id"])
    return feedback


def test_precomputed_grades_equal_inline_grades(monkeypatch):
    # Seed 3 offers a call within the first decisions, so both the discard
    # ranking and the call evaluation paths are compared.
    client = TestClient(api.app)
    monkeypatch.setattr(api, "_PRECOMPUTER", api._Precomputer())
    early = _play(client, 3, 8)
    _clear_caches()
    monkeypatch.setattr(api, "_PRECOMPUTER", None)
    inline = _play(client, 3, 8)
    assert {item["kind"] for item in inline} >= {"discard", "call"}
    assert early == inline


def test_act_reuses_the_precomputed_discard_ranking(monkeypatch):
    client = TestClient(api.app)
    monkeypatch.setattr(api, "_PRECOMPUTER", api._Precomputer())
    body = client.post("/api/trainer/new", json={"seed": 1}).json()
    assert body["decision"]["type"] == "discard"
    _wait(body["session_id"])
    misses = quiz._display_rank_cached.cache_info().misses
    response = client.post(f"/api/trainer/{body['session_id']}/act", json={
        "step": body["step"], "action": "discard",
        "tile": body["decision"]["position"]["drawn_tile"],
    })
    assert response.status_code == 200
    # The costly ranking came from the precompute, not a fresh computation.
    assert quiz._display_rank_cached.cache_info().misses == misses
    _wait(body["session_id"])


def test_act_reuses_the_precomputed_call_evaluation(monkeypatch):
    client = TestClient(api.app)
    monkeypatch.setattr(api, "_PRECOMPUTER", api._Precomputer())
    body = client.post("/api/trainer/new", json={"seed": 3}).json()
    while body["decision"]["type"] != "call":
        assert body["decision"]["type"] == "discard"
        body = client.post(f"/api/trainer/{body['session_id']}/act", json={
            "step": body["step"], "action": "discard",
            "tile": body["decision"]["position"]["drawn_tile"],
        }).json()
    _wait(body["session_id"])
    calls = []
    original = api.evaluate_call
    monkeypatch.setattr(api, "evaluate_call", lambda *a, **k: calls.append(1) or original(*a, **k))
    response = client.post(f"/api/trainer/{body['session_id']}/act", json={
        "step": body["step"], "action": "call", "option": None,
    })
    assert response.status_code == 200
    assert calls == []
    _wait(body["session_id"])


def test_failed_precompute_falls_back_to_inline_grading(monkeypatch):
    client = TestClient(api.app)
    monkeypatch.setattr(api, "_PRECOMPUTER", api._Precomputer())

    def broken(*_args):
        raise RuntimeError("precompute failed")

    monkeypatch.setattr(api, "_prepare", broken)
    body = client.post("/api/trainer/new", json={"seed": 1}).json()
    with pytest.raises(RuntimeError):
        api._SESSIONS[body["session_id"]].precompute.result(timeout=30)
    response = client.post(f"/api/trainer/{body['session_id']}/act", json={
        "step": body["step"], "action": "discard",
        "tile": body["decision"]["position"]["drawn_tile"],
    })
    assert response.status_code == 200
    assert response.json()["feedback"]["kind"] == "discard"


def test_a_newer_job_cancels_one_that_has_not_started():
    worker = api._Precomputer()
    started, gate = threading.Event(), threading.Event()

    def first():
        started.set()
        return gate.wait(10) and "first"

    running = worker.submit(first)
    assert started.wait(10)
    stale = worker.submit(lambda: "stale")
    latest = worker.submit(lambda: "latest")
    assert stale.cancelled()
    gate.set()
    assert running.result(timeout=10) == "first"
    assert latest.result(timeout=10) == "latest"


def test_answering_a_ron_offer_starts_the_next_decisions_grading(monkeypatch):
    # 胡／過 returns early because it is ungraded; the discard after a 過 must
    # still be prepared while the player thinks, like after any other answer.
    from taimahjong.analysis import AnalysisContext
    from taimahjong.trainer import TrainerWinDecision, play_trainer

    monkeypatch.setattr(api, "_PRECOMPUTER", api._Precomputer())
    following = next(play_trainer(1))
    offer = TrainerWinDecision(following.position, 0, 1)

    def game():
        yield offer
        yield following

    generator = game()
    session = api._TrainerSession(1, 0, 0, generator, next(generator), AnalysisContext())
    api._store_session("win-then-discard", session)
    response = TestClient(api.app).post(
        "/api/trainer/win-then-discard/act", json={"step": 0, "action": "win", "option": None},
    )
    assert response.status_code == 200
    assert session.precompute is not None
    _wait("win-then-discard")


def test_extra_work_runs_after_the_result_and_stops_for_the_player():
    worker = api._Precomputer()
    looping, finished = threading.Event(), threading.Event()

    def extra(stopped):
        looping.set()
        while not stopped():
            finished.wait(0.01)
        finished.set()

    result = worker.submit(lambda: "ready", then=extra)
    assert result.result(timeout=10) == "ready", "the grade must not wait for the extra work"
    assert looping.wait(10) and not finished.is_set()
    worker.yield_now()
    assert finished.wait(10)
    assert worker.submit(lambda: "next").result(timeout=10) == "next"


def test_a_newer_job_stops_the_extra_work():
    worker = api._Precomputer()
    looping = threading.Event()

    def extra(stopped):
        looping.set()
        while not stopped():
            threading.Event().wait(0.01)

    worker.submit(lambda: None, then=extra)
    assert looping.wait(10)
    assert worker.submit(lambda: "next").result(timeout=10) == "next"


@pytest.mark.parametrize("equal", [True, False])
def test_the_extra_comparison_changes_only_the_wording(monkeypatch, equal):
    client = TestClient(api.app)
    monkeypatch.setattr(api, "_PRECOMPUTER", None)
    body = client.post("/api/trainer/new", json={"seed": 1}).json()
    session = api._SESSIONS[body["session_id"]]
    pair = tuple(entry.discard for entry in quiz._rank(session.current.position, analysis=session.analysis)[:2])
    session.equivalent_pair = pair if equal else None
    feedback = client.post(f"/api/trainer/{body['session_id']}/act", json={
        "step": body["step"], "action": "discard", "tile": pair[1],
    }).json()
    assert feedback["feedback"].pop("top_pair_equivalent") is equal
    plain = client.post("/api/trainer/new", json={"seed": 1}).json()
    other = client.post(f"/api/trainer/{plain['session_id']}/act", json={
        "step": plain["step"], "action": "discard", "tile": pair[1],
    }).json()
    other["feedback"].pop("top_pair_equivalent")
    assert feedback["feedback"] == other["feedback"]
    assert feedback["scorecard"] == other["scorecard"]
