"""Endpoint coverage for the FastAPI layer (W1 of docs/ui-plan.md)."""

import pytest
from fastapi.testclient import TestClient

from server import api
from taimahjong import endgame


pytestmark = pytest.mark.timeout(30)


@pytest.fixture(autouse=True)
def fast_budgets(monkeypatch):
    """Shrink the Monte Carlo budgets so endpoint flows stay fast; the verdict
    machinery itself is covered at real budgets by test_quiz/test_trainer."""
    monkeypatch.setattr("taimahjong.quiz.EV_SIMS", 2)
    monkeypatch.setattr("taimahjong.quiz.REFINE_SIMS", 3)
    monkeypatch.setattr("taimahjong.quiz.ESCALATE_SIMS", 4)
    # A background precompute could outlive this test's budgets and refill the
    # caches below; tests/test_trainer_precompute.py covers it instead.
    monkeypatch.setattr(api, "_PRECOMPUTER", None)
    # The lru caches would otherwise leak results computed under other budgets
    # into (or out of) this module's tiny-budget runs.
    from taimahjong import quiz

    for cache in (
        api._quiz_position,
        api._endgame_position,
        quiz._rank_cached,
        quiz._display_rank_cached,
        api._calibration_context,
    ):
        cache.cache_clear()
    yield
    for cache in (
        api._quiz_position,
        api._endgame_position,
        quiz._rank_cached,
        quiz._display_rank_cached,
        api._calibration_context,
    ):
        clear = getattr(cache, "cache_clear", None)
        if clear:
            clear()


@pytest.fixture()
def client():
    api._SESSIONS.clear()
    return TestClient(api.app)


def _some_hand_tile(position: dict) -> int:
    return next(tile for tile, count in enumerate(position["hand"]) if count)


@pytest.mark.parametrize("exhaustive", [False, True])
def test_analysis_reports_actual_evaluated_legal_discard_types(client, exhaustive):
    response = client.post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z", "turns": 1,
        "sims": 1, "seed": 0, "exhaustive": exhaustive,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    discards = {row["discard"] for row in body["entries"] if not row["is_fold"]}
    assert body["evaluated_discard_count"] == len(discards)
    assert body["legal_discard_count"] == 12
    assert len(body["entries"]) == len(discards) + 1  # fold is not another type
    assert body["selection_method"] == (
        "all_legal_discards" if exhaustive else
        "pilot_confidence_bound_screen_then_point_top_k_with_fallback_plus_fold_opening"
    )
    assert body["candidate_scope"] == (
        "all_legal_discards" if exhaustive else "confidence_bound_screened"
    )
    if exhaustive:
        assert len(discards) == 12
    else:
        assert 5 <= len(discards) <= 6


def test_analysis_non_exhaustive_full_coverage_does_not_claim_screening(client):
    response = client.post("/api/ev/rank", json={
        "hand": "11112222333344445m", "turns": 0, "wall_remaining": 0,
        "sims": 1, "seed": 0, "exhaustive": False,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["turns"] == 0
    assert body["evaluated_discard_count"] == body["legal_discard_count"] == 5
    assert body["selection_method"] == "all_legal_discards"
    # Historical field still describes requested mode, not actual coverage.
    assert body["candidate_scope"] == "confidence_bound_screened"


def test_quiz_new_then_grade_roundtrip(client):
    created = client.post("/api/quiz/new", json={"seed": 1})
    assert created.status_code == 200
    position = created.json()["position"]
    assert sum(position["hand"]) in (17, 14, 11, 8, 5, 2)  # 17 minus 3 per declared meld
    assert position["wall_remaining"] > 0
    assert len(position["opponents"]) == 3
    assert all(isinstance(opponent["hand_count"], int) for opponent in position["opponents"])
    assert all(opponent["hand_count"] >= 0 for opponent in position["opponents"])
    assert created.json()["scheme"]["id"] == "3-1"
    assert created.json()["domain"] == "bot"
    assert created.json()["calibration_id"]
    assert created.json()["fallback_used"] is False

    graded = client.post("/api/quiz/grade", json={"seed": position["seed"], "tile": _some_hand_tile(position)})
    assert graded.status_code == 200
    grade = graded.json()["grade"]
    assert grade["verdict"] in {"best", "good", "inaccuracy", "mistake"}
    assert grade["ranking_state"] in {"clear", "marginal", "uncertain"}
    assert grade["ranking_uncertain"] is (grade["ranking_state"] != "clear")
    assert grade["ranked"] and not any(entry["is_fold"] for entry in grade["ranked"])
    assert isinstance(grade["explain"], str) and grade["explain"]
    assert graded.json()["scheme"]["id"] == "3-1"


def test_quiz_grade_rejects_a_tile_not_in_hand(client):
    position = client.post("/api/quiz/new", json={"seed": 1}).json()["position"]
    missing = next(tile for tile, count in enumerate(position["hand"]) if not count)
    response = client.post("/api/quiz/grade", json={"seed": position["seed"], "tile": missing})
    assert response.status_code == 422


def test_quiz_grade_honors_the_scoring_scheme(client, monkeypatch):
    # Observed terminal payments need enough trials to include a non-draw
    # outcome; keep the module-wide tiny budget for every other API test.
    monkeypatch.setattr("taimahjong.quiz.REFINE_SIMS", 24)
    from taimahjong import quiz
    quiz._display_rank_cached.cache_clear()

    # Both quiz endpoints select the drill *under the requested scheme* — the web
    # client re-generates on a scheme switch for exactly that reason
    # (static/js/quiz.js) — so a tile taken from the 底3台1 drill need not even
    # exist in the 底5台2 one. Ask each scheme for its own drill.
    def graded(extra: dict) -> dict:
        position = client.post("/api/quiz/new", json={"seed": 1, **extra}).json()["position"]
        body = {"seed": position["seed"], "tile": _some_hand_tile(position), **extra}
        return client.post("/api/quiz/grade", json=body).json()

    default = graded({})
    three_one = graded({"base_units": 3, "tai_units": 1})
    top = lambda response: response["grade"]["ranked"][0]["net_ev"]
    # An absent scheme means the house default (底3台1), down to the same drill.
    assert default["scheme"]["id"] == three_one["scheme"]["id"] == "3-1"
    assert top(default) == pytest.approx(top(three_one))
    assert graded({"base_units": 5, "tai_units": 2})["scheme"]["id"] == "5-2"
    assert graded({"scheme": "5-2"})["scheme"]["id"] == "5-2"

    # That the unit system actually moves the numbers is asserted on /api/ev/rank,
    # whose output is a pure function of its request. Comparing two independently
    # selected drills could not tell "the scheme was applied" apart from "the
    # drills differ", so such a check would pass even if the scheme were ignored.
    fixed = {"hand": "123m123p123s11122233z", "turns": 3, "sims": 24, "seed": 5}
    low = client.post("/api/ev/rank", json={**fixed, "base_units": 3, "tai_units": 1}).json()
    high = client.post("/api/ev/rank", json={**fixed, "base_units": 5, "tai_units": 2}).json()
    assert low["scheme"]["id"] == "3-1" and high["scheme"]["id"] == "5-2"
    assert high["entries"][0]["net_ev"] != pytest.approx(low["entries"][0]["net_ev"])


def test_grade_rejects_a_half_specified_scheme(client):
    position = client.post("/api/quiz/new", json={"seed": 1}).json()["position"]
    body = {"seed": position["seed"], "tile": _some_hand_tile(position), "base_units": 5}
    assert client.post("/api/quiz/grade", json=body).status_code == 422


def test_api_rejects_non_preset_or_conflicting_scheme(client):
    assert client.post("/api/score", json={
        "hand": "22z",
        "melds": "123m;456p;789s;111z;555z",
        "win_tile": "2z",
        "base_units": 4,
        "tai_units": 1,
    }).status_code == 422
    assert client.post("/api/score", json={
        "hand": "22z",
        "melds": "123m;456p;789s;111z;555z",
        "win_tile": "2z",
        "scheme": "3-1",
        "base_units": 5,
        "tai_units": 2,
    }).status_code == 422


def test_endgame_new_meets_the_pressure_filter(client, monkeypatch):
    # Cheap-budget EV gaps are noisy, so pin the gap floor low: the test is the
    # filter plumbing (wall/shanten/declared + tag), not the tuning value.
    monkeypatch.setattr(endgame, "ENDGAME_EV_GAP_MIN", 0.1)
    response = client.post("/api/endgame/new", json={"seed": 1})
    assert response.status_code == 200
    body = response.json()
    position = body["position"]
    assert position["wall_remaining"] <= endgame.ENDGAME_WALL_MAX
    assert position["shanten"] <= endgame.ENDGAME_SHANTEN_MAX or any(
        opponent["declared"] for opponent in position["opponents"]
    )
    assert body["tag"] in {"attack", "defense"}
    assert position["candidate_ev_gap"] >= 0.1

    graded = client.post("/api/endgame/grade", json={"seed": position["seed"], "tile": _some_hand_tile(position)})
    assert graded.status_code == 200
    assert graded.json()["tag"] == body["tag"]


def test_trainer_session_flow_discard_scorecard_and_reload(client):
    started = client.post("/api/trainer/new", json={
        "seed": 1, "human_seat": 0, "dealer_streak": 1, "scheme": "5-2",
    })
    assert started.status_code == 200
    state = started.json()
    session_id = state["session_id"]
    assert state["scorecard"] == {"decisions": 0, "best": 0, "loss": 0.0}
    assert state["scheme"]["id"] == "5-2"

    graded_discards = 0
    for _ in range(40):
        decision = state["decision"]
        if decision["type"] == "outcome":
            assert isinstance(decision["headline"], str)
            break
        if decision["type"] == "discard":
            move = {"step": state["step"], "action": "discard", "tile": _some_hand_tile(decision["position"])}
        else:  # kong or call: exercise the pass path
            move = {"step": state["step"], "action": decision["type"], "option": None}
        acted = client.post(
            f"/api/trainer/{session_id}/act",
            json={**move, "scheme": "5-2"},
        )
        assert acted.status_code == 200
        state = acted.json()
        assert state["feedback"]["verdict"] in {"best", "good", "inaccuracy", "mistake"}
        if state["feedback"]["kind"] == "discard":
            graded_discards += 1
        if graded_discards >= 2:
            break
    assert state["scorecard"]["decisions"] >= 1

    # Reload: GET returns the same step, decision, and last feedback.
    reloaded = client.get(f"/api/trainer/{session_id}")
    assert reloaded.status_code == 200
    assert reloaded.json()["step"] == state["step"]
    assert reloaded.json()["decision"] == state["decision"]
    assert reloaded.json()["feedback"] == state["feedback"]

    # Replaying a stale step must not advance the game a second time.
    stale = {"step": state["step"] - 1, "action": "discard", "tile": 0}
    assert client.post(f"/api/trainer/{session_id}/act", json=stale).status_code == 409


def test_trainer_payload_tells_player_when_hand_is_auto_locked(client, monkeypatch):
    from types import SimpleNamespace

    from taimahjong.ukeire import discard_analysis

    # Grading is unrelated to declaration visibility; run the real game and
    # advice rule while avoiding the discard EV calculation.
    monkeypatch.setattr(api, "grade", lambda *_args: SimpleNamespace(verdict="best", ev_loss=0.0))
    monkeypatch.setattr(api, "_grade_payload", lambda _result: {"verdict": "best", "ev_loss": 0.0})
    state = client.post("/api/trainer/new", json={"seed": 2419, "human_seat": 0}).json()
    position = state["decision"]["position"]
    assert state["migi_declared"] is False
    assert position["migi_declared"] is False
    tile = discard_analysis(
        tuple(position["hand"]), len(position["own_melds"]) + len(position["own_kong_details"]),
        (0,) * 34,
    )[0].discard

    response = client.post(f"/api/trainer/{state['session_id']}/act", json={
        "step": state["step"], "action": "discard", "tile": tile,
    })
    assert response.status_code == 200
    after = response.json()
    assert after["decision"]["type"] == "outcome"
    # A player whose hand is auto-locked must be told even if the next payload
    # is the outcome rather than another decision. Reload must retain it too.
    assert after["migi_declared"] is True
    assert after["decision"]["migi_declared"] is True
    reloaded = client.get(f"/api/trainer/{state['session_id']}").json()
    assert reloaded["migi_declared"] is True


def test_trainer_rejects_mid_session_scheme_switch(client):
    state = client.post("/api/trainer/new", json={"seed": 1, "scheme": "3-1"}).json()
    decision = state["decision"]
    move = {
        "step": state["step"],
        "action": decision["type"],
        "scheme": "5-2",
    }
    if decision["type"] == "discard":
        move["tile"] = _some_hand_tile(decision["position"])
    else:
        move["option"] = None
    response = client.post(f"/api/trainer/{state['session_id']}/act", json=move)
    assert response.status_code == 409
    assert response.json()["detail"] == "trainer scheme is fixed at session creation"


def test_trainer_act_validates_before_touching_the_generator(client):
    state = client.post("/api/trainer/new", json={"seed": 1}).json()
    session_id = state["session_id"]
    assert state["decision"]["type"] == "discard"
    missing = next(tile for tile, count in enumerate(state["decision"]["position"]["hand"]) if not count)
    bad = client.post(f"/api/trainer/{session_id}/act", json={"step": state["step"], "action": "discard", "tile": missing})
    assert bad.status_code == 422
    # The generator must have survived the rejected move: a legal one still works.
    good_tile = _some_hand_tile(state["decision"]["position"])
    good = client.post(f"/api/trainer/{session_id}/act", json={"step": state["step"], "action": "discard", "tile": good_tile})
    assert good.status_code == 200


def test_trainer_unknown_session_is_404(client):
    assert client.get("/api/trainer/nope").status_code == 404


def test_trainer_session_eviction_uses_recent_access(monkeypatch):
    monkeypatch.setattr(api, "_MAX_SESSIONS", 2)
    api._SESSIONS.clear()
    first_session, second_session, third_session = object(), object(), object()
    api._store_session("first", first_session)
    api._store_session("second", second_session)
    assert api._get_session("first") is first_session

    api._store_session("third", third_session)

    assert tuple(api._SESSIONS) == ("first", "third")


def test_trainer_send_failure_does_not_commit_score_or_feedback(monkeypatch):
    from taimahjong.analysis import AnalysisContext

    class FakeDecision:
        position = object()

    class Result:
        verdict = "best"
        ev_loss = 0.0

    current = FakeDecision()

    def failing_generator():
        yield current
        raise RuntimeError("injected send failure")

    generator = failing_generator()
    assert next(generator) is current
    session = api._TrainerSession(1, 0, 0, generator, current, AnalysisContext())
    api._SESSIONS.clear()
    api._store_session("session", session)
    monkeypatch.setattr(api, "TrainerDecision", FakeDecision)
    monkeypatch.setattr(api, "grade", lambda *_args: Result())
    monkeypatch.setattr(api, "_grade_payload", lambda _result: {})
    request = api.TrainerActRequest(step=0, action="discard", tile=0)

    with pytest.raises(api.HTTPException) as caught:
        api.trainer_act("session", request)

    assert caught.value.status_code == 422
    assert "injected send failure" in caught.value.detail
    assert session.step == 0
    assert session.score["decisions"] == 0
    assert session.feedback is None
    assert session.current is current
    with pytest.raises(api.HTTPException) as retry:
        api.trainer_act("session", request)
    assert retry.value.status_code == 404
    with pytest.raises(api.HTTPException) as get:
        api.trainer_get("session")
    assert get.value.status_code == 404
    assert session.score["decisions"] == 0



@pytest.mark.parametrize("payload", [
    {"opponents": [{"river": "2z", "dealer_streak": 2}]},
    {"river": "2z", "dealer_streak": 2},
])
def test_ev_rank_rejects_dealer_streak_on_non_dealer_opponent(client, payload):
    # A streak belongs to the dealer; silently zeroing it hid contradictory input.
    response = client.post("/api/ev/rank", json={"hand": "123456789m123p123s11z", "sims": 1, **payload})
    assert response.status_code == 422


def test_ev_rank_endpoint_with_opponent(client):
    response = client.post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z",
        "river": "9m9p1z",
        "sims": 4,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["turns"] > 0
    assert any(entry["is_fold"] for entry in body["entries"])
    assert "tenpai_estimate" in body["opponent"]
    assert body["scheme"]["id"] == "3-1"
    assert body["domain"] == "bot" and body["fallback_used"] is False


def test_ev_rank_endpoint_accepts_three_opponents(client, monkeypatch):
    captured = {}

    def capture_rank(_hand, opponents, _visible, **_kwargs):
        captured["opponents"] = opponents
        return []

    monkeypatch.setattr(api, "ev_rank", capture_rank)
    response = client.post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z",
        "opponents": [
            {"river": "9m"},
            {"river": "9p", "melds": "111p", "discard_count": 6},
            {"river": "1z", "is_dealer": True, "dealer_streak": 2},
        ],
        "turns": 1,
        "sims": 1,
    })

    assert response.status_code == 200
    assert len(captured["opponents"]) == 3
    assert captured["opponents"][1].melds
    assert captured["opponents"][0].discard_count == 1
    assert captured["opponents"][1].discard_count == 6
    assert captured["opponents"][2].is_dealer
    assert len(response.json()["opponents"]) == 3


def test_ev_rank_auto_turns_include_hidden_opponent_hands(client):
    response = client.post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z",
        "sims": 1,
    })

    assert response.status_code == 200
    # floor, not ceil: the actor has already drawn and discarded, so play
    # resumes downstream and the actor gets one fewer draw than the table.
    assert response.json()["turns"] == 14  # floor((136 - 14 dead - 17 own - 48 opponents) / 4)


def test_ev_rank_auto_turns_account_for_declared_kongs(monkeypatch):
    from taimahjong.analysis import AnalysisContext

    monkeypatch.setattr(api, "ev_rank", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(api, "_analysis_context", lambda _request: AnalysisContext())
    base = {"hand": "123m123p123s11122233z", "sims": 1}
    no_kongs = api.ev_rank_endpoint(api.EvRankRequest(**base))
    four_kongs = api.ev_rank_endpoint(api.EvRankRequest(**base, kongs=4))
    assert four_kongs["turns"] == no_kongs["turns"] - 1


def test_ev_rank_open_meld_does_not_shorten_the_live_wall(client):
    base = {
        "hand": "123m123p123s11122233z",
        "river": "9m",
        "sims": 1,
    }
    closed = client.post("/api/ev/rank", json=base)
    opened = client.post("/api/ev/rank", json={**base, "melds": "111p"})
    assert closed.status_code == opened.status_code == 200
    # The flowerless 14-tile dead wall leaves two more live-wall tiles; an
    # open meld remains inside its owner's fixed 16-tile holding.
    assert closed.json()["turns"] == opened.json()["turns"] == 14


def test_ev_rank_prefers_explicit_wall_remaining(client):
    response = client.post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z",
        "wall_remaining": 0,
        "sims": 1,
    })

    assert response.status_code == 200
    assert response.json()["turns"] == 0


def test_ev_rank_rejects_melds_without_river(client):
    response = client.post("/api/ev/rank", json={"hand": "123m123p123s11122233z", "melds": "111z"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sims", 5_001),
        ("turns", 25),
        ("wall_remaining", 137),
        ("sims", 0),
        ("turns", -1),
        ("wall_remaining", -1),
    ],
)
def test_ev_rank_rejects_budgets_outside_safe_bounds(client, field, value):
    response = client.post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z",
        "wall_remaining": 0,
        "sims": 1,
        field: value,
    })

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        (
            "/api/ev/rank",
            {"hand": "123m123p123s11122233z", "wall_remaining": 0, "sims": 1},
        ),
        (
            "/api/ukeire",
            {"hand": "4678s123m789m22p1z", "melds_declared": 1},
        ),
    ],
)
def test_api_rejects_unknown_request_fields(client, path, payload):
    response = client.post(path, json={**payload, "unexpected": True})

    assert response.status_code == 422


def test_ev_rank_rejects_unknown_nested_opponent_fields():
    with pytest.raises(ValueError, match="unexpected"):
        api.EvRankRequest(
            hand="123m123p123s11122233z",
            opponents=[{"river": "9m", "unexpected": True}],
            turns=1,
            sims=1,
        )


def test_score_endpoint_matches_engine(client):
    from taimahjong.scoring import score_hand, WinContext
    from taimahjong.tiles import parse_tiles

    response = client.post("/api/score", json={"hand": "123m111555666777z22z", "win_tile": "2z", "self_draw": True})
    assert response.status_code == 200
    body = response.json()
    expected = score_hand(parse_tiles("123m111555666777z22z"), (), WinContext(winning_tile=_tile("2z"), self_draw=True))
    assert body["total_tai"] == expected.total_tai
    assert body["value_units"] == expected.value_units
    assert body["scheme"]["id"] == "3-1"


@pytest.mark.parametrize(("scheme", "expected"), [("3-1", 7), ("5-2", 13)])
def test_score_known_four_tai_hand_uses_requested_preset(client, scheme, expected):
    response = client.post("/api/score", json={
        "hand": "22z",
        "melds": "123m;456p;789s;555z;666z",
        "win_tile": "2z",
        "scheme": scheme,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["total_tai"] == 4
    assert body["value_units"] == expected
    assert body["scheme"]["id"] == scheme


def test_score_endpoint_rejects_more_than_four_physical_copies(client):
    response = client.post("/api/score", json={
        "hand": "111123m456p789s22z",
        "melds": "111m",
        "win_tile": "2z",
    })

    assert response.status_code == 422
    assert "more than four" in response.json()["detail"]


def test_score_endpoint_rejects_impossible_heavenly_context(client):
    response = client.post("/api/score", json={
        "hand": "22z",
        "melds": "123m;456p;789s;111z;555z",
        "win_tile": "2z",
        "heavenly": True,
        "migi": True,
    })

    assert response.status_code == 422
    assert "heavenly" in response.json()["detail"]


def _tile(text: str) -> int:
    from taimahjong.tiles import parse_tiles

    counts = parse_tiles(text)
    return next(tile for tile, count in enumerate(counts) if count)


def test_ukeire_discard_mode_ranks_the_best_cut(client):
    # A 17-tile post-draw hand returns per-discard analysis. This hand's only
    # tenpai-reaching cut is 九萬 (index 8), so it must top the shanten-sorted list.
    response = client.post("/api/ukeire", json={"hand": "119m456m123p789p456s78s"})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "discard"
    best = body["discards"][0]
    assert best["discard"] == 8 and best["shanten_after"] == 0
    assert best["total"] > 0 and best["ukeire"]


def test_ukeire_accept_mode_for_a_called_shape(client):
    # A 13-tile hand with one declared meld returns the current acceptance,
    # used by the chi/pon compare lesson.
    response = client.post("/api/ukeire", json={"hand": "4678s123m789m22p1z", "melds_declared": 1})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "accept"
    assert body["shanten"] >= 0 and body["total"] >= 0


def test_ukeire_rejects_a_wrong_size_hand(client):
    assert client.post("/api/ukeire", json={"hand": "123m"}).status_code == 422


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_static_spa_is_served_at_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "台灣麻將教室" in response.text
    assert client.get("/js/main.js").status_code == 200
    assert client.get("/style.css").status_code == 200


@pytest.mark.parametrize('self_draw, name', [(True, '海底撈月'), (False, '河底撈魚')])
def test_score_endpoint_last_tile_and_menqing_option(client, self_draw, name):
    payload = {'hand': '111m456789p234s55789s', 'win_tile': '2s', 'self_draw': self_draw}
    ordinary = client.post('/api/score', json={**payload, 'menqing_self_draw_three': False}).json()
    response = client.post('/api/score', json={**payload, 'last_tile': True})
    assert response.status_code == 200
    last = response.json()
    assert any(name in item['name'] and item['tai'] == 1 for item in last['items'])
    assert last['total_tai'] == ordinary['total_tai'] + 1 + int(self_draw)


@pytest.mark.parametrize("live_draw", [False, True])
def test_ev_rank_passes_real_position_context(client, monkeypatch, live_draw):
    captured = []

    def rank(*args, **kwargs):
        captured.append(kwargs["context_template"])
        return []

    monkeypatch.setattr(api, "ev_rank", rank)
    response = client.post("/api/ev/rank", json={
        "hand": "123m456m123p789s333z55p", "seat_wind": "3z",
        "wall_remaining": 17, "turns": 1, "sims": 1,
        "opening_live_draw": live_draw,
    })
    assert response.status_code == 200
    assert captured[0].context.seat_wind == 29
    assert captured[0].wall_remaining == 17
    assert captured[0].opening_live_draw is live_draw


@pytest.mark.parametrize("seed, expected", [(1, "ron"), (7, "tsumo"), (5, "draw")])
def test_trainer_terminal_payload_reveals_winning_hand_and_tai(client, monkeypatch, seed, expected):
    from taimahjong import trainer
    from taimahjong.trainer import TrainerDecision, TrainerOutcome, play_trainer

    cached_score = trainer._cached_score_hand
    settled_scores = []

    def settlement_score(*args):
        before = cached_score.cache_info()
        result = cached_score(*args)
        assert cached_score.cache_info().misses == before.misses, "outcome must reuse settlement scoring"
        settled_scores.append(result)
        return result

    monkeypatch.setattr(trainer, "_cached_score_hand", settlement_score)
    # Use a real completed trainer hand without paying for per-discard grading.
    generator = play_trainer(seed)
    outcome = next(generator)
    while not isinstance(outcome, TrainerOutcome):
        position = outcome.position
        tile = position.drawn_tile
        if tile is None or not position.hand[tile]:
            tile = next(tile for tile, count in enumerate(position.hand) if count)
        outcome = generator.send(tile if isinstance(outcome, TrainerDecision) else None)
    assert outcome.outcome == expected
    state = client.post("/api/trainer/new", json={"seed": seed}).json()
    api._SESSIONS[state["session_id"]].current = outcome
    response = client.get(f"/api/trainer/{state['session_id']}")
    assert response.status_code == 200
    payload = response.json()["decision"]
    if expected == "draw":
        assert payload["winner_hand"] is None
        assert payload["winning_tile"] is None
        assert payload["score"] is None
        return
    if expected == "ron":
        assert payload["human_dealt_in"] is True
    assert outcome.score is settled_scores[-1]
    assert len(payload["winner_hand"]) == 34
    assert payload["winner_hand"][payload["winning_tile"]] > 0
    assert payload["winner_melds"], "these wins include exposed sets"
    assert all(len(meld) == 3 for meld in payload["winner_melds"])
    assert [detail["tiles"] for detail in payload["winner_meld_details"]] == payload["winner_melds"]
    declared = len(payload["winner_melds"]) + len(payload["winner_kong_details"])
    assert sum(payload["winner_hand"]) == 17 - 3 * declared
    score = payload["score"]
    assert score["items"] == [{"name": name, "tai": tai} for name, tai in outcome.score.items]
    assert sum(item["tai"] for item in score["items"]) == score["total_tai"]
    assert score["value"] == 3 + score["total_tai"]


@pytest.mark.parametrize("kind", ["call", "kong"])
def test_trainer_option_payload_reports_refinement_and_uncertainty(client, monkeypatch, kind):
    from types import SimpleNamespace
    from taimahjong import trainer
    from taimahjong.analysis import AnalysisContext

    position = next(trainer.play_trainer(1)).position
    if kind == "call":
        decision = trainer.TrainerCallDecision(position, 0, 1, (trainer.CallOption("pon", (0, 0, 0), (0, 0)),))
        estimate = lambda ev: SimpleNamespace(net_ev=ev, trial_values=(ev,) * 4, trial_strata=())
        monkeypatch.setattr(trainer, "_option_rank", lambda *_args: (10.0, 0))
        monkeypatch.setattr(trainer, "_pass_estimate", lambda *_args: estimate(1.0))
        monkeypatch.setattr(trainer, "_refine_call_discard", lambda *_args: estimate(0.95))
    else:
        decision = trainer.TrainerKongDecision(position, (trainer.KongOption("concealed", 0, 3),))
        monkeypatch.setattr(trainer, "_kong_pass_ev", lambda *_args: 1.0)
        monkeypatch.setattr(trainer, "_kong_option_ev", lambda *_args: 0.95)

    def game():
        yield decision
        yield trainer.TrainerDecision(position)

    generator = game()
    assert next(generator) is decision
    session = api._TrainerSession(1, 0, 0, generator, decision, AnalysisContext())
    api._store_session("refined-options", session)
    response = client.post("/api/trainer/refined-options/act", json={"step": 0, "action": kind, "option": None})
    assert response.status_code == 200
    feedback = response.json()["feedback"]
    assert feedback["pass_ev"] == 1.0
    assert feedback["option_evs"] == [0.95]
    assert feedback["table_sims"] == trainer.quiz.REFINE_SIMS
    assert feedback["best_index"] is None
    assert feedback["ranking_state"] == ("marginal" if kind == "call" else "uncertain")
    assert feedback["ranking_uncertain"] is True
    assert feedback["indistinguishable_indices"] == [None, 0]


@pytest.mark.parametrize("settled", [True, False])
def test_a_taken_open_kong_stops_for_a_grade_only_when_it_is_settled(client, monkeypatch, settled):
    from types import SimpleNamespace
    from taimahjong import trainer
    from taimahjong.analysis import AnalysisContext

    position = next(trainer.play_trainer(1)).position
    options = (trainer.CallOption("kong", (0,) * 4, (0,) * 3), trainer.CallOption("pon", (0,) * 3, (0,) * 2))
    decision = trainer.TrainerCallDecision(position, 0, 1, options)
    estimate = lambda ev: SimpleNamespace(
        net_ev=ev, trial_values=(ev + 0.1, ev - 0.1) * 4, trial_strata=tuple(range(8)),
    )
    monkeypatch.setattr(trainer, "_option_rank", lambda *_args: (0.0, 1))
    monkeypatch.setattr(trainer, "_pass_estimate", lambda *_args: estimate(1.0))
    monkeypatch.setattr(trainer, "_refine_call_discard", lambda *_args: estimate(0.0))
    monkeypatch.setattr(trainer, "_open_kong_estimate", lambda *_args: (-1.0 if settled else 1.0, 0.1))
    sent = []

    def game():
        sent.append((yield decision))
        yield trainer.TrainerDecision(position)

    generator = game()
    assert next(generator) is decision
    session = api._TrainerSession(1, 0, 0, generator, decision, AnalysisContext())
    api._store_session("open-kong", session)
    body = client.post("/api/trainer/open-kong/act", json={"step": 0, "action": "call", "option": 0}).json()
    assert sent == [0]
    assert (body["step"], body["decision"]["type"]) == (1, "discard")
    if not settled:
        assert body["feedback"] is None
        assert body["scorecard"] == {"decisions": 0, "best": 0, "loss": 0.0}
        return
    assert body["feedback"]["verdict"] == "mistake"
    assert body["feedback"]["option_evs"] == [pytest.approx(-1.0), 0.0]
    assert body["scorecard"] == {"decisions": 1, "best": 0, "loss": pytest.approx(2.0)}


@pytest.mark.parametrize("option,took", [(0, True), (None, False)])
def test_trainer_win_choice_is_sent_through_and_never_graded(client, option, took):
    """胡／過 (#136) reaches the engine as a bool and leaves the scorecard alone."""
    from taimahjong import trainer
    from taimahjong.analysis import AnalysisContext

    position = next(trainer.play_trainer(1)).position
    decision = trainer.TrainerWinDecision(position, 0, 1)
    sent = []

    def game():
        sent.append((yield decision))
        yield trainer.TrainerDecision(position)

    generator = game()
    assert next(generator) is decision
    session = api._TrainerSession(1, 0, 0, generator, decision, AnalysisContext())
    api._store_session("win-choice", session)
    payload = client.get("/api/trainer/win-choice").json()
    assert payload["decision"]["type"] == "win"
    assert (payload["decision"]["offered_tile"], payload["decision"]["discarder"]) == (0, 1)

    wrong = client.post("/api/trainer/win-choice/act", json={"step": 0, "action": "call", "option": None})
    assert wrong.status_code == 422
    bad = client.post("/api/trainer/win-choice/act", json={"step": 0, "action": "win", "option": 1})
    assert bad.status_code == 422

    response = client.post("/api/trainer/win-choice/act", json={"step": 0, "action": "win", "option": option})
    assert response.status_code == 200
    body = response.json()
    assert sent == [took]
    assert body["feedback"] is None
    assert body["scorecard"] == {"decisions": 0, "best": 0, "loss": 0.0}
    assert body["step"] == 1
    assert body["decision"]["type"] == "discard"


@pytest.mark.parametrize("discard_count,status", [(6, 200), (3, 422)])
def test_ev_rank_legacy_discard_count(client, monkeypatch, discard_count, status):
    captured = []

    def capture_rank(_hand, opponents, _visible, **_kwargs):
        captured.extend(opponents)
        return []

    monkeypatch.setattr(api, "ev_rank", capture_rank)
    response = client.post("/api/ev/rank", json={
        "hand": "123m123p123s11122233z",
        "river": "3456m", "discard_count": discard_count,
        "turns": 1, "sims": 1,
    })
    assert response.status_code == status
    if status == 200:
        assert captured[0].discard_count == 6
        assert captured[0].lookup_turn == 7
