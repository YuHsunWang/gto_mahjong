"""FastAPI JSON layer over the taimahjong engine (W1 of docs/ui-plan.md).

Wraps the existing quiz / endgame / trainer / EV / scoring entry points as
JSON endpoints and (from W2 on) serves the static SPA.  EV grading stays
synchronous — the client renders the frozen position with a "計算 EV 中"
state while the request runs, the same 3-state flow the Streamlit app uses.

Run locally with::

    uvicorn server.api:app --reload
"""

from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from concurrent.futures import CancelledError, Future
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from random import SystemRandom
from typing import Any

# `uvicorn server.api:app` from the repo root works, but running the module
# directly puts server/ (not the repo root) on sys.path — same guard as webapp.
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from taimahjong import drill_bank, rollout_parallel
from taimahjong.analysis import AnalysisContext, CalibrationProvider
from taimahjong.attack_defense import grade as grade_attack_defense
from taimahjong.calibration import Calibration
from taimahjong.config import DEFAULT_GAME_CONFIG, GameConfig, RulesConfig
from taimahjong.danger import (
    DeclaredKong,
    DeclaredMeld,
    OpponentView,
    RiverEntry,
    fold_score,
    kong_tiles,
    meld_tiles,
    parse_river,
    tenpai_score,
)
from taimahjong.drill_bank import DrillQuestion
from taimahjong.ev import (
    EVRankEntry,
    TileAccounting,
    WinValueContext,
    ev_rank,
    paired_delta_moments,
    remaining_draws,
)
from taimahjong.mistake_label import MistakeLabel, label_mistake
from taimahjong.lessons import LESSONS, match_lesson
from taimahjong.midgame_corpus import MidgameCase, sample_case
from taimahjong.midgame_exit import case_observation
from taimahjong.quiz import (
    EV_EFFECT_SIZE_MIN,
    GOOD_DELTA,
    QuizGrade,
    QuizPosition,
    equivalent_top_pair,
    explain,
    grade,
    prepare_grade,
    scaled_threshold,
)
from taimahjong.scoring import DEFAULT_SCHEME, ScoringScheme, WinContext, score_hand
from taimahjong.tiles import parse_tiles
from taimahjong.shanten import shanten
from taimahjong.ukeire import discard_analysis, ukeire
from taimahjong.trainer import (
    CallEvaluation,
    KongEvaluation,
    TrainerCallDecision,
    TrainerDecision,
    TrainerKongDecision,
    TrainerOutcome,
    TrainerWinDecision,
    evaluate_call,
    evaluate_kong,
    play_trainer,
)



@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # Only the served app forks rollout workers; scripts, the CLI and tests
    # that do not enter this lifespan keep the serial default.
    previous = rollout_parallel.workers()
    rollout_parallel.set_workers(min(_MAX_ROLLOUT_WORKERS, os.cpu_count() or 1))
    try:
        yield
    finally:
        rollout_parallel.set_workers(previous)


app = FastAPI(title="台灣麻將教室 API", lifespan=_lifespan)

_LOGGER = logging.getLogger(__name__)
_RANDOM = SystemRandom()
_MAX_SESSIONS = 64
_MAX_ROLLOUT_WORKERS = 8


# ---------------------------------------------------------------------------
# Input parsing (compact tile notation, shared with the CLI / Streamlit app)


def _tile_from_compact(text: str) -> int:
    counts = parse_tiles(text)
    found = [tile for tile, count in enumerate(counts) if count]
    if len(found) != 1 or counts[found[0]] != 1:
        raise ValueError("expected exactly one tile, e.g. 3m")
    return found[0]


def _parse_melds(text: str) -> list[tuple[int, int, int]]:
    if not text.strip():
        return []
    melds: list[tuple[int, int, int]] = []
    for item in text.split(";"):
        counts = parse_tiles(item.strip())
        tiles = tuple(tile for tile, count in enumerate(counts) for _ in range(count))
        if len(tiles) != 3:
            raise ValueError("each meld must be exactly three tiles, e.g. 123s;777s")
        melds.append(tiles)
    return melds


def _add_counts(*groups: tuple[int, ...] | list[int]) -> tuple[int, ...]:
    counts = [0] * 34
    for group in groups:
        for tile, count in enumerate(group):
            counts[tile] += count
    return tuple(counts)


def _opponent_discard_counts(opponent: OpponentView) -> tuple[int, ...]:
    counts = [0] * 34
    for entry in opponent.river:
        counts[entry.tile if isinstance(entry, RiverEntry) else entry] += 1
    return tuple(counts)


def _opponent_holding_counts(opponent: OpponentView) -> tuple[int, ...]:
    counts = [0] * 34
    for meld in opponent.melds:
        for tile in meld_tiles(meld):
            counts[tile] += 1
    return tuple(counts)


_CALIBRATION_PROVIDER = CalibrationProvider(
    Path(__file__).resolve().parents[1] / "data" / "calibration.json"
)


@lru_cache(maxsize=1)
def _calibration_context():
    return _CALIBRATION_PROVIDER.load()


def _calibration() -> Calibration | None:
    """Compatibility accessor for tests and callers that only need the table."""
    return _calibration_context().calibration


# ---------------------------------------------------------------------------
# Serialization


def _river_payload(river) -> list[dict[str, Any]]:
    return [{"tile": entry.tile, "origin": entry.origin} for entry in river]


def _meld_detail_payload(meld) -> dict[str, Any]:
    detail = meld if isinstance(meld, DeclaredMeld) else None
    return {
        "tiles": list(meld_tiles(meld)),
        "called_tile": None if detail is None else detail.called_tile,
        "called_from_seat": None if detail is None else detail.called_from_seat,
        "called_from_discard_number": (
            None if detail is None else detail.called_from_discard_number
        ),
    }


def _kong_detail_payload(kong, hide_concealed: bool = False) -> dict[str, Any]:
    tile, concealed = kong_tiles(kong)
    if concealed and hide_concealed:
        # An opponent's concealed-kong tile is hidden information (#128).
        return {
            "tile": None, "concealed": True, "kong_type": "concealed",
            "called_tile": None, "called_from_seat": None,
            "called_from_discard_number": None,
        }
    detail = kong if isinstance(kong, DeclaredKong) else None
    return {
        "tile": tile,
        "concealed": concealed,
        "kong_type": (
            ("concealed" if concealed else "open") if detail is None else detail.kong_type
        ),
        "called_tile": tile if detail is not None and detail.called_from_seat is not None else None,
        "called_from_seat": None if detail is None else detail.called_from_seat,
        "called_from_discard_number": (
            None if detail is None else detail.called_from_discard_number
        ),
    }


def _position_payload(position: QuizPosition) -> dict[str, Any]:
    return {
        "seed": position.seed,
        "seat": position.seat,
        "turn": position.turn,
        "drawn_tile": position.drawn_tile,
        "hand": list(position.hand),
        "own_river": _river_payload(position.own_river),
        "migi_declared": position.migi_declared,
        "own_melds": [list(meld_tiles(meld)) for meld in position.own_melds],
        "own_meld_details": [
            _meld_detail_payload(meld) for meld in position.own_melds
        ],
        "own_kong_details": [
            _kong_detail_payload(kong) for kong in position.own_kongs
        ],
        "opponents": [
            {
                "seat": opponent.seat,
                "river": _river_payload(opponent.river),
                "melds": [list(meld_tiles(meld)) for meld in opponent.melds],
                "meld_details": [
                    _meld_detail_payload(meld) for meld in opponent.melds
                ],
                "kong_details": [
                    _kong_detail_payload(kong, hide_concealed=True) for kong in opponent.kongs
                ],
                "declared": opponent.declared,
                "declared_at": opponent.declared_at,
                "tenpai_estimate": opponent.tenpai_estimate,
                "fold_estimate": opponent.fold_estimate,
                "is_dealer": opponent.is_dealer,
                "dealer_streak": opponent.dealer_streak,
                "hand_count": opponent.hand_count,
                "discard_count": opponent.discard_count,
            }
            for opponent in position.opponents
        ],
        "shanten": position.shanten,
        "wall_remaining": position.wall_remaining,
        "draws_remaining": position.draws_remaining,
        "is_dealer": position.is_dealer,
        "dealer_streak": position.dealer_streak,
        "candidate_ev_gap": position.candidate_ev_gap,
    }


def _entry_payload(entry: EVRankEntry) -> dict[str, Any]:
    payload = {
        "discard": entry.discard,
        "is_fold": entry.is_fold,
        "label": entry.label,
        "net_ev": entry.net_ev,
        "p_win": entry.p_win,
        "survival_adjusted_p_win": entry.survival_adjusted_p_win,
        "p_draw": entry.p_draw,
        "mean_win_value": entry.mean_win_value,
        "risk_ev": entry.risk_ev,
        "sample_count": entry.sample_count,
        "win_count": entry.win_count,
        "value_sum": entry.value_sum,
        "value_sumsq": entry.value_sum_squares,
        "se": entry.standard_error,
        "ci95": [entry.ci95_low, entry.ci95_high],
    }
    if entry.action_plan is not None:
        payload["action_plan"] = {
            "first_discard": entry.action_plan.first_discard,
            "safe_inventory": list(entry.action_plan.safe_inventory),
            "principles": list(entry.action_plan.principles),
        }
    return payload


def _top_gap_payload(
    entries: tuple[EVRankEntry, ...] | list[EVRankEntry],
    scheme: ScoringScheme = DEFAULT_SCHEME,
) -> dict[str, Any] | None:
    ranked = sorted(entries, key=lambda entry: (-entry.net_ev, entry.discard))
    if len(ranked) < 2:
        return None
    moments = paired_delta_moments(ranked[0], ranked[1])
    # paired_delta_moments always marks its result post-selection, including
    # empty/mismatched trial paths, so unavailable uncertainty stays uncertain.
    payload = moments.payload(scaled_threshold(EV_EFFECT_SIZE_MIN, scheme))
    payload.update({
        "top_discard": ranked[0].discard,
        "top_is_fold": ranked[0].is_fold,
        "runner_up_discard": ranked[1].discard,
        "runner_up_is_fold": ranked[1].is_fold,
    })
    return payload


def _mistake_label_payload(label: MistakeLabel | None) -> dict[str, Any] | None:
    """The optional Jev concept label, or ``None`` when it was not asked for.

    ``None`` is the offline default: without ``TYPESAFE_API_KEY`` the client
    renders the same feedback it rendered before labels existed.
    """
    if label is None or label.label == "no_concept_error":
        return None
    return {
        "label": label.label,
        "confidence": label.confidence,
        "probabilities": label.probabilities,
    }


def _grade_payload(result: QuizGrade) -> dict[str, Any]:
    label = label_mistake(result, include_no_concept_error=True)
    lesson = match_lesson(result, label)
    return {
        "verdict": result.verdict,
        # The scheme-scaled cut-offs behind `verdict`, so the UI bands the other
        # discards exactly as verdict_for_delta would.
        "verdict_thresholds": {
            "good": scaled_threshold(GOOD_DELTA, result.scheme),
            "inaccuracy": scaled_threshold(1.0, result.scheme),
        },
        "marginal": result.marginal,
        "ranking_uncertain": result.ranking_uncertain,
        "ranking_state": result.ranking_state,
        "ev_delta": result.ev_delta,
        "ev_loss": result.ev_loss,
        "refined_sims": result.refined_sims,
        "rank_position": result.rank_position,
        "best": _entry_payload(result.best),
        "chosen": _entry_payload(result.chosen),
        "ranked": [_entry_payload(entry) for entry in result.ranked],
        "defense_policy": (
            None
            if result.defense_policy is None
            else _entry_payload(result.defense_policy)
        ),
        "top1_vs_top2": _top_gap_payload(result.ranked, result.scheme),
        "explain": explain(result),
        "mistake_label": _mistake_label_payload(label),
        "matched_lesson": (
            None if lesson is None else {
                "id": lesson.lesson_id,
                "source": lesson.source,
                "title": next(item["title"] for item in LESSONS if item["id"] == lesson.lesson_id),
                "scores": lesson.scores,
            }
        ),
    }


# ---------------------------------------------------------------------------
# Quiz + endgame drills (stateless: the seed reproduces the position)


# 底/台 payout scheme. Absent → the house default (底3台1). A caller may send
# the preset id or the exact pair; no third product scheme is accepted.
class ApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SchemeRequest(ApiRequest):
    scheme: str | None = None
    base_units: int | None = None
    tai_units: int | None = None


def _game_config(request: Any, default: GameConfig = DEFAULT_GAME_CONFIG) -> GameConfig:
    scheme_id = getattr(request, "scheme", None)
    base = getattr(request, "base_units", None)
    tai = getattr(request, "tai_units", None)
    if scheme_id is None and base is None and tai is None:
        return default
    if base is None or tai is None:
        if scheme_id is not None and base is None and tai is None:
            try:
                return GameConfig.from_id(scheme_id)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from None
        raise HTTPException(status_code=422, detail="base_units and tai_units must be given together")
    try:
        pair = GameConfig.from_pair(base, tai)
        identified = pair if scheme_id is None else GameConfig.from_id(scheme_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    if pair != identified:
        raise HTTPException(status_code=422, detail="scheme id and base_units/tai_units disagree")
    return pair


def _analysis_context(request: Any, default: GameConfig = DEFAULT_GAME_CONFIG) -> AnalysisContext:
    return AnalysisContext(_game_config(request, default), _calibration_context())


def _analysis_payload(analysis: AnalysisContext) -> dict[str, Any]:
    return analysis.payload()


class SeedRequest(SchemeRequest):
    seed: int | None = None


class GradeRequest(SchemeRequest):
    seed: int
    tile: int


def _new_seed(requested: int | None) -> int:
    return _RANDOM.randrange(1, 1_000_000) if requested is None else requested


def _engine(call, *args):
    """Run an engine entry point, mapping its input errors to HTTP 422."""
    try:
        return call(*args)
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=422, detail=str(error))


def _drill_question(mode: str, requested: int | None) -> tuple[int, DrillQuestion, QuizPosition]:
    number = drill_bank.question_number(mode, _new_seed(requested))
    return number, *drill_bank.question(mode, number)


# The ranking of the drill question on screen, started while the player thinks.
_DRILL_RANKING: tuple[Any, Future] | None = None


def _drill_new(mode: str, request: SeedRequest) -> dict[str, Any]:
    global _DRILL_RANKING
    analysis = _analysis_context(request)
    number, question, position = _engine(_drill_question, mode, request.seed)
    if _PRECOMPUTER is not None:
        _DRILL_RANKING = (
            (position, analysis),
            _PRECOMPUTER.submit(prepare_grade, position, analysis.game.scheme, analysis),
        )
    return {
        # The question's number in the bank is what a client sends back.
        "position": {**_position_payload(position), "seed": number},
        "tag": question.tag(analysis.game.scheme_id),
        **_analysis_payload(analysis),
    }


def _drill_grade(mode: str, request: GradeRequest) -> dict[str, Any]:
    analysis = _analysis_context(request)
    _, question, position = _engine(_drill_question, mode, request.seed)
    started = _DRILL_RANKING
    if started is not None and started[0] == (position, analysis):
        _wait_for(started[1])
    result = _engine(grade, position, request.tile, analysis.game.scheme, analysis)
    return {
        "grade": _grade_payload(result),
        "tag": question.tag(analysis.game.scheme_id),
        **_analysis_payload(analysis),
    }


@app.post("/api/quiz/new")
def quiz_new(request: SeedRequest) -> dict[str, Any]:
    return _drill_new("quiz", request)


@app.post("/api/quiz/grade")
def quiz_grade(request: GradeRequest) -> dict[str, Any]:
    return _drill_grade("quiz", request)


@app.post("/api/endgame/new")
def endgame_new(request: SeedRequest) -> dict[str, Any]:
    return _drill_new("endgame", request)


@app.post("/api/endgame/grade")
def endgame_grade(request: GradeRequest) -> dict[str, Any]:
    return _drill_grade("endgame", request)


class AttackDefenseNewRequest(ApiRequest):
    game_seed: int | None = Field(default=None, ge=0, le=2**32 - 1, strict=True)
    selection_seed: int | None = Field(default=None, ge=0, le=2**32 - 1, strict=True)


class AttackDefenseGradeRequest(ApiRequest):
    game_seed: int = Field(ge=0, le=2**32 - 1, strict=True)
    selection_seed: int = Field(ge=0, le=2**32 - 1, strict=True)
    attack_tile: int = Field(ge=0, le=33, strict=True)
    defense_tile: int = Field(ge=0, le=33, strict=True)


@lru_cache(maxsize=128)
def _attack_defense_case(game_seed: int, selection_seed: int) -> MidgameCase:
    return sample_case(game_seed, selection_seed)


def _attack_defense_payload(case: MidgameCase) -> dict[str, Any]:
    """Explicit public-field allowlist; never serialize the full game state.

    OpponentView represents kongs as triplets for danger calculations. For
    display, use the original public sets so all four kong tiles are shown.
    """
    observation = case_observation(case)
    opponents = []
    for offset in (1, 2, 3):
        seat = (observation.seat + offset) % 4
        player = case.state.players[seat]
        kongs = [_kong_detail_payload(kong, hide_concealed=True) for kong in player.kongs]
        melds = [list(meld_tiles(meld)) for meld in player.melds]
        details = [_meld_detail_payload(meld) for meld in player.melds]
        for kong in kongs:
            tiles = [kong["tile"]] * 4
            melds.append(tiles)
            details.append({**kong, "tiles": tiles, "kind": "kong"})
        opponents.append({
            "seat": seat, "river": _river_payload(player.river),
            "melds": melds, "meld_details": details, "kong_details": kongs,
            "hand_count": sum(player.hand), "is_dealer": seat == 0,
            "dealer_streak": observation.dealer_streak if seat == 0 else 0,
        })
    return {
        "seat": observation.seat, "dealer_seat": 0,
        "is_dealer": observation.seat == 0, "dealer_streak": observation.dealer_streak,
        "turn": observation.turn, "drawn_tile": observation.drawn_tile,
        "hand": list(observation.hand), "own_river": _river_payload(observation.river),
        "own_melds": [list(meld_tiles(meld)) for meld in observation.melds],
        "own_meld_details": [_meld_detail_payload(meld) for meld in observation.melds],
        "own_kong_details": [_kong_detail_payload(kong) for kong in observation.kongs],
        "opponents": opponents, "wall_remaining": observation.wall_remaining,
    }


@app.post("/api/attack-defense/new")
def attack_defense_new(request: AttackDefenseNewRequest) -> dict[str, Any]:
    game_seed = _new_seed(request.game_seed)
    selection_seed = _new_seed(request.selection_seed)
    case = _engine(_attack_defense_case, game_seed, selection_seed)
    return {
        "game_seed": game_seed, "selection_seed": selection_seed,
        "position": _attack_defense_payload(case),
    }


@app.post("/api/attack-defense/grade")
def attack_defense_grade(request: AttackDefenseGradeRequest) -> dict[str, Any]:
    case = _engine(_attack_defense_case, request.game_seed, request.selection_seed)
    result = _engine(grade_attack_defense, case_observation(case), request.attack_tile, request.defense_tile)
    return {"grade": result}


# ---------------------------------------------------------------------------
# Trainer sessions (in-memory, single-user local tool per docs/ui-plan.md)


@dataclass
class _TrainerSession:
    seed: int
    human_seat: int
    dealer_streak: int
    generator: Any
    current: Any  # TrainerDecision | TrainerKongDecision | TrainerCallDecision | TrainerWinDecision | TrainerOutcome
    analysis: AnalysisContext
    step: int = 0
    failed: bool = False
    score: dict[str, float] = field(default_factory=lambda: {"decisions": 0, "best": 0, "loss": 0.0})
    feedback: dict[str, Any] | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    precompute: Future | None = None  # grading inputs for ``current``, started early
    # ``current``'s two leading discards, once extra simulation shows them equally good.
    equivalent_pair: tuple[int, int] | None = None


class _Precomputer:
    """One daemon worker that computes a decision's grading inputs early.

    Grading is slow (seconds of Monte Carlo), but its costly part does not
    depend on the player's choice, so it can run while the player thinks.
    Only the newest job matters in this single-user tool: submitting a job
    cancels the previous one if it has not started yet. A running job cannot
    be interrupted and finishes first.

    ``then`` is optional extra work for the time left. It runs after the
    future is resolved, so nobody waits for it, and gets a ``stopped`` check
    that turns true as soon as :meth:`yield_now` or a newer job wants the CPU.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._latest: Future | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def yield_now(self) -> None:
        """Stop the extra work of the current job at its next check."""
        self._stop.set()

    def submit(self, call, *args, then=None) -> Future:
        future: Future = Future()
        with self._lock:
            self._stop.set()
            self._stop = stop = threading.Event()
            if self._latest is not None:
                self._latest.cancel()
            self._latest = future
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="trainer-precompute", daemon=True)
                self._thread.start()
        self._jobs.put((future, call, args, then, stop))
        return future

    def _run(self) -> None:
        while True:
            future, call, args, then, stop = self._jobs.get()
            if not future.set_running_or_notify_cancel():
                continue
            try:
                future.set_result(call(*args))
            except BaseException as error:  # handed to the request that waits on it
                future.set_exception(error)
                continue
            if then is not None:
                try:
                    then(stop.is_set)
                except Exception:  # optional work: the grade never depends on it
                    _LOGGER.exception("extra simulation failed")


# None turns precomputation off (the endpoint tests do, to keep budgets and
# caches under their own control).
_PRECOMPUTER: _Precomputer | None = _Precomputer()


def _prepare(item: Any, analysis: AnalysisContext):
    """The choice-independent grading work trainer_act would do for ``item``."""
    scheme = analysis.game.scheme
    if isinstance(item, TrainerDecision):
        prepare_grade(item.position, scheme, analysis)  # result lands in quiz's cache
        return None
    if isinstance(item, TrainerKongDecision):
        return evaluate_kong(item, scheme=scheme, analysis=analysis)
    return evaluate_call(item, scheme=scheme, analysis=analysis)


def _start_precompute(session: _TrainerSession) -> None:
    item = session.current
    session.equivalent_pair = None
    if _PRECOMPUTER is None or not isinstance(item, (TrainerDecision, TrainerKongDecision, TrainerCallDecision)):
        session.precompute = None
        return

    def compare_top_pair(stopped) -> None:
        pair = equivalent_top_pair(item.position, session.analysis, stopped)
        if session.current is item:
            session.equivalent_pair = pair

    session.precompute = _PRECOMPUTER.submit(
        _prepare, item, session.analysis,
        then=compare_top_pair if isinstance(item, TrainerDecision) else None,
    )


def _await_precompute(session: _TrainerSession):
    """Wait for the current decision's early work; None means compute inline.

    The early work calls the same deterministic functions with the same
    arguments as the inline path, so using it never changes a grade. If it was
    cancelled or failed, the inline call recomputes and reports any error.
    """
    future, session.precompute = session.precompute, None
    if _PRECOMPUTER is not None:
        _PRECOMPUTER.yield_now()
    return None if future is None else _wait_for(future)


def _wait_for(future: Future):
    try:
        return future.result()
    except (CancelledError, Exception):
        return None


_SESSIONS: OrderedDict[str, _TrainerSession] = OrderedDict()
_SESSIONS_LOCK = threading.Lock()


def _store_session(session_id: str, session: _TrainerSession) -> None:
    with _SESSIONS_LOCK:
        _SESSIONS[session_id] = session
        while len(_SESSIONS) > _MAX_SESSIONS:
            _SESSIONS.popitem(last=False)


class TrainerNewRequest(SchemeRequest):
    seed: int | None = None
    human_seat: int = 0
    dealer_streak: int = 0


class TrainerActRequest(SchemeRequest):
    step: int
    action: str  # "discard" | "kong" | "call" | "win"
    tile: int | None = None  # discard only
    option: int | None = None  # kong/call: option index, or None to skip/pass; win: 0 = 胡, None = 過


def _decision_payload(item: Any) -> dict[str, Any]:
    from taimahjong.trainer_evidence import evidence_payload
    if isinstance(item, TrainerOutcome):
        return {
            "type": "outcome",
            "outcome": item.outcome,
            "headline": item.headline,
            "human_won": item.human_won,
            "human_dealt_in": item.human_dealt_in,
            "robbed_kong": item.robbed_kong,
            "winner": item.winner,
            "discarder": item.discarder,
            "point_delta": item.point_delta,
            "turns": item.turns,
            "winner_hand": list(item.winner_hand) if item.winner_hand is not None else None,
            "winning_tile": item.winning_tile,
            "winner_melds": [list(meld_tiles(meld)) for meld in item.winner_melds],
            "winner_meld_details": [_meld_detail_payload(meld) for meld in item.winner_melds],
            "winner_kong_details": [_kong_detail_payload(kong) for kong in item.winner_kongs],
            "score": None if item.score is None else {
                "items": [{"name": name, "tai": tai} for name, tai in item.score.items],
                "total_tai": item.score.total_tai,
                "value": item.winner_value,
            },
            "dealer_streak_in": item.dealer_streak_in,
            "next_dealer_streak": item.next_dealer_streak,
            "next_human_seat": item.next_human_seat,
            "migi_declared": item.migi_declared,
        }
    if isinstance(item, TrainerKongDecision):
        return {
            "type": "kong",
            "public_evidence": evidence_payload(item.public_evidence, item.position),
            "position": _position_payload(item.position),
            "options": [
                {"kind": option.kind, "tile": option.tile, "post_shanten": option.post_shanten}
                for option in item.options
            ],
        }
    if isinstance(item, TrainerWinDecision):
        return {
            "type": "win",
            "public_evidence": evidence_payload(item.public_evidence, item.position),
            "position": _position_payload(item.position),
            "offered_tile": item.offered_tile,
            "discarder": item.discarder,
        }
    if isinstance(item, TrainerCallDecision):
        return {
            "type": "call",
            "public_evidence": evidence_payload(item.public_evidence, item.position),
            "position": _position_payload(item.position),
            "offered_tile": item.offered_tile,
            "discarder": item.discarder,
            "options": [
                {"kind": option.kind, "meld": list(option.meld), "consumed": list(option.consumed)}
                for option in item.options
            ],
        }
    assert isinstance(item, TrainerDecision)
    return {"type": "discard", "position": _position_payload(item.position),
            "public_evidence": evidence_payload(item.public_evidence, item.position)}


def _session_payload(session_id: str, session: _TrainerSession) -> dict[str, Any]:
    _check_session(session)
    return {
        "session_id": session_id,
        "step": session.step,
        "seed": session.seed,
        "human_seat": session.human_seat,
        "dealer_streak": session.dealer_streak,
        "migi_declared": (
            session.current.migi_declared
            if isinstance(session.current, TrainerOutcome)
            else session.current.position.migi_declared
        ),
        "scorecard": dict(session.score),
        "decision": _decision_payload(session.current),
        "feedback": session.feedback,
        **_analysis_payload(session.analysis),
    }


def _get_session(session_id: str) -> _TrainerSession:
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="unknown trainer session")
        _SESSIONS.move_to_end(session_id)
        return session


@app.post("/api/trainer/new")
def trainer_new(request: TrainerNewRequest) -> dict[str, Any]:
    seed = _new_seed(request.seed)
    analysis = _analysis_context(request)
    generator = _engine(
        play_trainer, seed, request.human_seat,
        ("attack", "cautious", "attack", "cautious"),
        request.dealer_streak, analysis,
    )
    first = _engine(next, generator)
    session = _TrainerSession(
        seed, request.human_seat, request.dealer_streak, generator, first, analysis,
    )
    _start_precompute(session)
    session_id = uuid.uuid4().hex
    _store_session(session_id, session)
    return _session_payload(session_id, session)


@app.get("/api/trainer/{session_id}")
def trainer_get(session_id: str) -> dict[str, Any]:
    session = _get_session(session_id)
    with session.lock:
        return _session_payload(session_id, session)


def _record(session: _TrainerSession, feedback: dict[str, Any]) -> None:
    top_pair = feedback.get("top1_vs_top2")
    chosen = feedback.get("chosen")
    # Match the UI's ≈ marker: uncertainty applies only to the top pair.
    tied = (
        feedback.get("ranking_state", "clear") != "clear"
        and top_pair is not None
        and chosen is not None
        and chosen["discard"] in (top_pair["top_discard"], top_pair["runner_up_discard"])
    )
    session.score["decisions"] += 1
    session.score["best"] += int(feedback["verdict"] == "best" or tied)
    session.score["loss"] += 0.0 if tied else feedback["ev_loss"]


def _validate_option(options, option: int | None) -> int | None:
    """Map the client's option field to the generator protocol (None = pass)."""
    if option is None:
        return None
    if not 0 <= option < len(options):
        raise HTTPException(status_code=422, detail="option index out of range")
    return option


def _check_session(session: _TrainerSession) -> None:
    if session.failed:
        raise HTTPException(status_code=404, detail="trainer session failed; start a new hand")


def _advance_session(session: _TrainerSession, choice):
    try:
        return session.generator.send(choice)
    except Exception:
        # A generator that raises is closed; retrying cannot restore its state.
        session.failed = True
        raise


@app.post("/api/trainer/{session_id}/act")
def trainer_act(session_id: str, request: TrainerActRequest) -> dict[str, Any]:
    session = _get_session(session_id)
    with session.lock:
        _check_session(session)
        if request.step != session.step:
            raise HTTPException(status_code=409, detail=f"stale step {request.step}, session is at {session.step}")
        item = session.current
        if isinstance(item, TrainerOutcome):
            raise HTTPException(status_code=409, detail="hand is already over")
        requested = _game_config(request, session.analysis.game)
        if requested != session.analysis.game:
            raise HTTPException(
                status_code=409,
                detail="trainer scheme is fixed at session creation",
            )
        analysis = session.analysis
        scheme = analysis.game.scheme

        if isinstance(item, TrainerDecision):
            if request.action != "discard" or request.tile is None:
                raise HTTPException(status_code=422, detail="current decision expects action=discard with a tile")
            # grade() validates the tile before anything is sent into the
            # generator — a bad send would terminate the game generator.
            _await_precompute(session)  # fills grade()'s ranking cache
            result = _engine(grade, item.position, request.tile, scheme, analysis)
            feedback = {
                "kind": "discard", "chosen_tile": request.tile, **_grade_payload(result),
                # A pick outside the ranked candidates can join the top pair.
                "top_pair_equivalent": session.equivalent_pair is not None and (
                    session.equivalent_pair == tuple(entry.discard for entry in result.ranked[:2])
                ),
            }
            next_item = _engine(_advance_session, session, request.tile)
        elif isinstance(item, TrainerKongDecision):
            if request.action != "kong":
                raise HTTPException(status_code=422, detail="current decision expects action=kong")
            choice = _validate_option(item.options, request.option)
            evaluation = _await_precompute(session)
            if not isinstance(evaluation, KongEvaluation):
                evaluation = evaluate_kong(item, scheme=scheme, analysis=analysis)
            result = evaluation.verdict_for(choice)
            feedback = {
                "kind": "kong",
                "choice": choice,
                "verdict": result.verdict,
                "marginal": result.marginal,
                "ev_delta": result.ev_delta,
                "ev_loss": result.ev_loss,
                "refined_sims": result.refined_sims,
                "best_ev": result.best_ev,
                "best_index": evaluation.best_index,
                "pass_ev": evaluation.pass_ev,
                "option_evs": list(evaluation.option_evs),
                "table_sims": evaluation.best_ev_sims,
                "ranking_state": evaluation.ranking_state,
                "ranking_uncertain": evaluation.ranking_uncertain,
                "indistinguishable_indices": list(evaluation.indistinguishable_indices),
            }
            next_item = _engine(_advance_session, session, choice)
        elif isinstance(item, TrainerWinDecision):
            if request.action != "win" or request.option not in (0, None):
                raise HTTPException(status_code=422, detail="current decision expects action=win with option 0 (胡) or null (過)")
            # 胡／過 is not graded: it adds no feedback and no scorecard entry.
            session.current = _engine(_advance_session, session, request.option == 0)
            session.feedback = None
            session.step += 1
            _start_precompute(session)
            return _session_payload(session_id, session)
        elif isinstance(item, TrainerCallDecision):
            if request.action != "call":
                raise HTTPException(status_code=422, detail="current decision expects action=call")
            choice = _validate_option(item.options, request.option)
            evaluation = _await_precompute(session)
            if not isinstance(evaluation, CallEvaluation):
                evaluation = evaluate_call(item, scheme=scheme, analysis=analysis)
            result = evaluation.verdict_for(choice)
            feedback = {
                "kind": "call",
                "choice": choice,
                "verdict": result.verdict,
                "marginal": result.marginal,
                "ev_delta": result.ev_delta,
                "ev_loss": result.ev_loss,
                "refined_sims": result.refined_sims,
                "best_ev": result.best_ev,
                "best_index": evaluation.best_index,
                "pass_ev": evaluation.pass_ev,
                "option_evs": list(evaluation.option_evs),
                "table_sims": evaluation.best_ev_sims,
                "ranking_state": evaluation.ranking_state,
                "ranking_uncertain": evaluation.ranking_uncertain,
                "indistinguishable_indices": list(evaluation.indistinguishable_indices),
            }
            next_item = _engine(_advance_session, session, choice)
        else:  # pragma: no cover - the isinstance set above is exhaustive
            raise HTTPException(status_code=500, detail="unknown decision type")

        session.current = next_item
        _start_precompute(session)
        _record(session, feedback)
        session.feedback = feedback
        session.step += 1
        return _session_payload(session_id, session)


# ---------------------------------------------------------------------------
# Stateless analysis: EV ranking and hand scoring


class EvOpponentRequest(ApiRequest):
    river: str = ""
    melds: str = ""
    declared_at: int | None = None
    discard_count: int | None = Field(default=None, ge=0)
    # Whether the modeled opponent is the dealer. Settlement always treats one
    # seat as the dealer, so leaving this unset does not remove the premium —
    # it lands on whichever seat the sampler filled first, and the defensive
    # loss estimate then prices that same opponent as a non-dealer.
    is_dealer: bool = False
    dealer_streak: int = Field(default=0, ge=0, le=32)


class EvRankRequest(SchemeRequest):
    hand: str
    # Legacy top-level fields remain the exact one-opponent wire format.
    river: str = ""
    melds: str = ""
    declared_at: int | None = None
    discard_count: int | None = Field(default=None, ge=0)
    is_dealer: bool = False
    dealer_streak: int = Field(default=0, ge=0, le=32)
    opponents: list[EvOpponentRequest] = Field(default_factory=list, max_length=3)
    visible: str = ""
    turns: int = Field(default=0, ge=0, le=24)  # 0 = derive from wall_remaining or the visible pool
    wall_remaining: int | None = Field(default=None, ge=0, le=136)
    kongs: int = Field(default=0, ge=0, le=16)
    sims: int = Field(default=400, ge=1, le=5_000)
    seed: int = 7
    exhaustive: bool = False
    seat_wind: str | None = None
    opening_live_draw: bool = False


class ScoreRequest(SchemeRequest):
    hand: str
    win_tile: str
    melds: str = ""
    self_draw: bool = False
    last_tile: bool = False
    menqing_self_draw_three: bool = True
    dealer: bool = False
    dealer_streak: int = 0
    migi: bool = False
    heavenly: bool = False
    earthly: bool = False
    round_wind: str | None = None
    seat_wind: str | None = None


@app.post("/api/ev/rank")
def ev_rank_endpoint(request: EvRankRequest) -> dict[str, Any]:
    def run() -> dict[str, Any]:
        analysis = _analysis_context(request)
        counts = parse_tiles(request.hand)

        def build_opponent(source: EvRankRequest | EvOpponentRequest) -> OpponentView:
            if not source.river:
                raise ValueError("opponent state requires the opponent's river")
            opponent = OpponentView(
                parse_river(source.river),
                _parse_melds(source.melds),
                source.declared_at,
                discard_count=source.discard_count,
                is_dealer=source.is_dealer,
                dealer_streak=source.dealer_streak,
            )
            opponent.validate()
            return opponent

        legacy_present = bool(
            request.river
            or request.melds
            or request.declared_at is not None
            or request.discard_count is not None
            or request.is_dealer
            or request.dealer_streak
        )
        if request.opponents and legacy_present:
            raise ValueError("use either legacy opponent fields or opponents, not both")
        opponents = (
            [build_opponent(source) for source in request.opponents]
            if request.opponents
            else [build_opponent(request)] if legacy_present else []
        )
        other_out_of_hands = (0,) * 34 if not request.visible.strip() else parse_tiles(request.visible)
        accounting = TileAccounting(
            _add_counts(
                other_out_of_hands,
                *(_opponent_discard_counts(opponent) for opponent in opponents),
            ),
            _add_counts(*(
                _opponent_holding_counts(opponent)
                for opponent in opponents
            )),
        )
        visible = accounting.visible
        if request.wall_remaining is not None and request.wall_remaining < 0:
            raise ValueError("wall_remaining must be non-negative")
        if request.turns:
            turns = request.turns
        elif request.wall_remaining is not None:
            turns = remaining_draws(counts, accounting, wall_remaining=request.wall_remaining)
        else:
            turns = remaining_draws(counts, accounting, kongs=request.kongs)
        seat_wind = None if request.seat_wind is None else _tile_from_compact(request.seat_wind)
        entries = ev_rank(
            counts, opponents, visible,
            turns=turns, sims=request.sims, seed=request.seed,
            context_template=WinValueContext(
                WinContext(winning_tile=0, seat_wind=seat_wind, dealer=seat_wind == 27),
                wall_remaining=request.wall_remaining,
                opening_live_draw=request.opening_live_draw,
            ),
            calibration=analysis.calibration.calibration,
            opponent_shanten=analysis.calibration.opponent_shanten,
            scheme=analysis.game.scheme,
            exhaustive=request.exhaustive,
        )
        evaluated_count = len({entry.discard for entry in entries if not entry.is_fold})
        legal_count = sum(count > 0 for count in counts)
        payload: dict[str, Any] = {
            "turns": turns,
            "entries": [_entry_payload(entry) for entry in entries],
            "exhaustive": request.exhaustive,
            # Count reported push candidates only; the separate continuation
            # policy is not a new discard type. Targeted quiz re-evaluations
            # never enter this stateless analysis result.
            "evaluated_discard_count": evaluated_count,
            "legal_discard_count": legal_count,
            # For partial coverage: CI-screen, then point top-K of survivors;
            # if fewer than K survive, point top-K of all candidates instead.
            # Include the fold opening if absent. Fully covered results need
            # no screening qualification, regardless of the requested mode.
            "selection_method": (
                "all_legal_discards" if evaluated_count == legal_count
                else "pilot_confidence_bound_screen_then_point_top_k_with_fallback_plus_fold_opening"
            ),
            # Retain this legacy identifier for existing API consumers.
            "candidate_scope": (
                "all_legal_discards"
                if request.exhaustive
                else "confidence_bound_screened"
            ),
            "top1_vs_top2": _top_gap_payload(entries, analysis.game.scheme),
            **_analysis_payload(analysis),
        }
        if opponents and not request.opponents:
            opponent = opponents[0]
            payload["opponent"] = {
                "tenpai_estimate": tenpai_score(opponent).score,
                "fold_estimate": fold_score(opponent, []),
            }
        elif opponents:
            payload["opponents"] = [
                {
                    "tenpai_estimate": tenpai_score(
                        opponent,
                    ).score,
                    "fold_estimate": fold_score(opponent, []),
                }
                for opponent in opponents
            ]
        return payload

    return _engine(run)


@app.post("/api/score")
def score_endpoint(request: ScoreRequest) -> dict[str, Any]:
    def run() -> dict[str, Any]:
        config = _game_config(request)
        melds = tuple(_parse_melds(request.melds))
        context = WinContext(
            winning_tile=_tile_from_compact(request.win_tile),
            self_draw=request.self_draw,
            last_tile=request.last_tile,
            rules=RulesConfig(menqing_self_draw_three=request.menqing_self_draw_three),
            dealer=request.dealer,
            dealer_streak=request.dealer_streak,
            migi_declared=request.migi,
            heavenly=request.heavenly,
            earthly=request.earthly,
            exposed_melds=len(melds),
            round_wind=None if request.round_wind is None else _tile_from_compact(request.round_wind),
            seat_wind=None if request.seat_wind is None else _tile_from_compact(request.seat_wind),
        )
        result = score_hand(parse_tiles(request.hand), melds, context)
        return {
            "items": [{"name": name, "tai": tai} for name, tai in result.items],
            "total_tai": result.total_tai,
            "value_units": result.value_in(config.scheme),
            "base_units": config.scheme.base_units,
            "tai_units": config.scheme.tai_units,
            "scheme": config.payload(),
        }

    return _engine(run)


# ---------------------------------------------------------------------------
# Tile acceptance (進張) for the teaching section — pure efficiency, no EV/Monte
# Carlo, so it is fast and deterministic.


class UkeireRequest(ApiRequest):
    hand: str
    melds_declared: int = 0
    visible: str = ""


def _ukeire_tiles(accepted: dict[int, int]) -> list[dict[str, int]]:
    return [{"tile": tile, "copies": copies} for tile, copies in sorted(accepted.items())]


@app.post("/api/ukeire")
def ukeire_endpoint(request: UkeireRequest) -> dict[str, Any]:
    """Shanten + tile acceptance for a hand.

    A post-draw hand (17 tiles minus 3 per declared meld) returns the ranked
    per-discard analysis (which tile to cut); a pre-draw hand (16 minus 3 per
    meld) returns the current hand's acceptance (used to compare call shapes).
    """
    def run() -> dict[str, Any]:
        counts = parse_tiles(request.hand)
        seen = None if not request.visible.strip() else parse_tiles(request.visible)
        melds = request.melds_declared
        total = sum(counts)
        if total == 17 - 3 * melds:
            analyses = discard_analysis(counts, melds, seen)
            return {
                "mode": "discard",
                "discards": [
                    {
                        "discard": a.discard,
                        "shanten_after": a.shanten_after,
                        "total": a.total,
                        "ukeire": _ukeire_tiles(a.ukeire),
                    }
                    for a in analyses
                ],
            }
        if total == 16 - 3 * melds:
            accepted = ukeire(counts, melds, seen)
            return {
                "mode": "accept",
                "shanten": shanten(counts, melds),
                "total": sum(accepted.values()),
                "ukeire": _ukeire_tiles(accepted),
            }
        raise ValueError(
            f"hand has {total} tiles; expected {17 - 3 * melds} (post-draw) or {16 - 3 * melds} (pre-draw) for {melds} declared meld(s)"
        )

    return _engine(run)


@app.get("/api/lessons")
def lessons() -> list[dict[str, Any]]:
    return LESSONS


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# The W2 SPA is served from server/static/ when it exists; declared after the
# API routes so /api/* always wins over the catch-all static mount.
_STATIC_DIR = Path(__file__).resolve().parent / "static"
if _STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="static")
