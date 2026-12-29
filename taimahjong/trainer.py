"""Interactive, step-through self-play for "play a hand to completion" training.

A generator drives one seeded game and pauses (``yield``) at every discard the
human seat must make, handing back a :class:`~taimahjong.quiz.QuizPosition` the
caller can render and grade with the existing quiz tooling.  The caller sends
the chosen tile back with ``generator.send(tile)`` and the game continues,
resolving opponents with the same bot policies and rules as
:func:`taimahjong.selfplay.play_game`.

Trainer scope (deliberate, documented):
- The human seat may make every legal self-draw 暗槓/加槓 choice and pon/chi call
  choices, plus any legal 大明槓; opponents retain the existing no-kong
  trainer behavior.
- No flowers or guo-shui are modelled, matching the self-play simplifications.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import partial
from math import hypot
from random import Random
from typing import Literal

from . import quiz  # budget/adaptive constants read live (quiz.*) so tests can monkeypatch them
from . import rollout_parallel
from .analysis import AnalysisContext, DEFAULT_ANALYSIS_CONTEXT
from .calibration import Calibration
from .config import DEFAULT_RULES, RulesConfig, resolve_ron_claims
from .danger import DeclaredKong, DeclaredMeld, KongLike, MeldLike, kong_tiles, meld_tiles
from .ev import EVRankEntry, FLOWERLESS_DEAD_WALL_TILES, WinValueContext, paired_delta_moments, declaration_ev, evaluate_discard, evaluate_pass, ev_rank, remaining_draws, robbed_kong_risk
from .moments import ClusteredSampleMoments, SampleMoments
from .trainer_evidence import TrainerPublicCapture, TrainerPublicEvidence
from .opponent_shanten import OpponentShanten
from .quiz import EV_TOP_K, QuizPosition, _evaluation_seed, _position_from
from .scoring import DEFAULT_SCHEME, ScoreResult, ScoringScheme, WinContext
from .ukeire import discard_analysis
from .selfplay import (
    DEALER_SEAT,
    DISCARD_CALL_CUTOFF_LIVE_TILES,
    KONG_DEAD_WALL_BACKFILL_TILES,
    Player,
    RiverEntry,
    _apply_big_kong,
    _best_call,
    _cached_shanten,
    _cached_score_hand,
    _choose_discard,
    _declare_kong,
    _declared,
    _decision_snapshot,
    _is_first_draw,
    _legal_call_options,
    _policy_call_options,
    _robbing_winners,
    _settle_ron_winners,
    _settlement,
)

# Budgets for grading a 大明槓 the player took (:func:`evaluate_open_kong`).
OPEN_KONG_SIMS = 2000  # over all replacement tiles together
OPEN_KONG_OTHER_SIMS = 2000  # for each other answer
OPEN_KONG_Z = 2.576  # two-sided 99%


@dataclass(frozen=True)
class TrainerDecision:
    """A discard the human seat must make; render/grade via quiz tooling."""

    position: QuizPosition
    public_evidence: TrainerPublicEvidence | None = None


@dataclass(frozen=True)
class CallOption:
    """One rule-legal 大明槓/pon/chi on an opponent's discard."""

    kind: str  # "kong", "pon", or "chi"
    meld: tuple[int, ...]  # the completed 3- or 4-tile set (sorted)
    consumed: tuple[int, ...]  # tiles taken from the concealed hand


@dataclass(frozen=True)
class TrainerCallDecision:
    """A 大明槓/pon/chi the human MAY declare on an opponent's discard (or pass).

    ``position`` reuses the quiz view for rendering (its ``drawn_tile`` carries
    the callable tile, relabelled by the UI). ``options`` are the legal calls;
    the caller sends back an int index to call that option, or None/-1 to pass.
    """

    position: QuizPosition
    offered_tile: int
    discarder: int
    options: tuple[CallOption, ...]
    public_evidence: TrainerPublicEvidence | None = None


@dataclass(frozen=True)
class TrainerWinDecision:
    """The human may ron on an opponent's discard (胡) or pass it (過).

    ``position`` is the same view as a call decision (its ``drawn_tile`` carries
    the offered tile). Send True to win or False to pass; a passed tile is
    過水 (#136): the human cannot ron it again until their own next discard.
    """

    position: QuizPosition
    offered_tile: int
    discarder: int
    public_evidence: TrainerPublicEvidence | None = None


@dataclass(frozen=True)
class KongOption:
    """One rule-legal self-draw kong the human may declare."""

    kind: str  # "concealed" (暗槓) or "added" (加槓)
    tile: int
    post_shanten: int


@dataclass(frozen=True)
class TrainerKongDecision:
    """A rule-legal self-draw 暗槓/加槓 the human MAY declare (or skip).

    ``position`` is the ordinary post-draw quiz view. The caller sends an option
    index to declare, or None/-1 to continue to the normal discard.
    """

    position: QuizPosition
    options: tuple[KongOption, ...]
    public_evidence: TrainerPublicEvidence | None = None


@dataclass(frozen=True)
class CallVerdict(quiz.Verdict):
    """A call choice's :class:`~taimahjong.quiz.Verdict` plus the best action's EV
    at the verdict's final budget (for display consistency)."""

    best_ev: float


@dataclass(frozen=True)
class CallEvaluation:
    """EV of each call option plus passing, analysis-tool style.

    ``pass_ev`` and ``option_evs`` use REFINE_SIMS, as does the best action.
    The cheap stage selects only each option's post-call discard. Grading can
    escalate the best/chosen pair near a verdict boundary. A 大明槓 is not
    simulated here (None): only taking one asks for :func:`evaluate_open_kong`.
    """

    pass_ev: float
    option_evs: tuple[float | None, ...]  # REFINE_SIMS estimates, aligned with options
    best_index: int | None  # index into options, or None if passing ranks best
    best_ev: float  # best action re-estimated at ``best_ev_sims``
    best_ev_sims: int  # budget that produced ``best_ev``
    decision: "TrainerCallDecision" = field(compare=False, repr=False)
    base_seed: int = 0
    # Each option's cheap-best post-call discard; refine re-estimates just that
    # single discard (not the whole post-call ranking), so a call refine costs
    # the same one-discard budget as a discard refine.
    option_best_discards: tuple[int | None, ...] = ()
    scheme: ScoringScheme = DEFAULT_SCHEME
    analysis: AnalysisContext = field(default=DEFAULT_ANALYSIS_CONTEXT, compare=False, repr=False)

    action_estimates: tuple[EVRankEntry | None, ...] = field(default=(), compare=False, repr=False)

    @property
    def indistinguishable_indices(self) -> tuple[int | None, ...]:
        return _option_uncertainty(self)[0]

    @property
    def ranking_state(self) -> str:
        return _option_uncertainty(self)[1]

    @property
    def ranking_uncertain(self) -> bool:
        return self.ranking_state != "clear"

    def _action_ev(self, choice: int | None, sims: int) -> float:
        """Re-estimate one action (pass or an option) at ``sims`` under the seed."""
        if choice is None:
            return _refine_pass(
                self.decision, self.base_seed, sims, self.scheme,
                self.analysis.calibration.calibration,
                self.analysis.calibration.opponent_shanten,
            )
        return _refine_option(
            self.decision, self.decision.options[choice],
            self.option_best_discards[choice], self.base_seed, sims, self.scheme,
            self.analysis.calibration.calibration,
            self.analysis.calibration.opponent_shanten,
        )

    def _action_shanten(self, choice: int | None) -> int:
        """Shanten used to gate adaptive refinement for this action."""
        if choice is None:
            return self.decision.position.shanten
        option = self.decision.options[choice]
        if option.kind == "kong":
            post = list(self.decision.position.hand)
            post[option.meld[0]] -= 3
            return _cached_shanten(
                tuple(post),
                len(self.decision.position.own_melds)
                + len(self.decision.position.own_kongs)
                + 1,
            )
        post, melds, _ = _post_call(self.decision.position, option)
        return _cached_shanten(post, len(melds) + len(self.decision.position.own_kongs))

    def verdict_for(self, choice: int | None) -> CallVerdict:
        """Grade a call choice via the shared adaptive resolver: the best and
        chosen actions re-estimated at REFINE_SIMS, escalated to ESCALATE_SIMS
        only when the ev_delta hugs a boundary and both actions are near tenpai."""
        if choice == self.best_index:
            # Same action, same CRN seed: an exact tie, never escalated.
            tie = quiz.Verdict.exact_tie(self.best_ev_sims)
            return CallVerdict(tie.verdict, tie.ev_delta, tie.refined_sims, tie.marginal, self.best_ev)

        def estimate(sims: int) -> tuple[float, float]:
            # Reuse only the budget that actually produced self.best_ev.
            best_ev = self.best_ev if sims == self.best_ev_sims else self._action_ev(self.best_index, sims)
            return best_ev - (
                (self.pass_ev if choice is None else self.option_evs[choice])
                if sims == self.best_ev_sims else self._action_ev(choice, sims)
            ), best_ev

        # Gate on whichever refined hand is farther from tenpai, keeping both
        # actions' escalation cheap.
        gate_shanten = max(self._action_shanten(self.best_index), self._action_shanten(choice))
        outcome, best_ev = quiz.resolve_adaptive(estimate, gate_shanten, self.scheme)
        return CallVerdict(outcome.verdict, outcome.ev_delta, outcome.refined_sims, outcome.marginal, best_ev)


@dataclass(frozen=True)
class OpenKongEvaluation(CallEvaluation):
    """A 大明槓 the player took, once the simulation tells it from the best other
    answer. ``option_evs`` now holds its value; the other answers use
    OPEN_KONG_OTHER_SIMS."""

    ranking_state = "clear"  # the comparison being graded, by construction
    indistinguishable_indices = ()

    def verdict_for(self, choice: int) -> CallVerdict:
        if choice == self.best_index:
            tie = quiz.Verdict.exact_tie(self.best_ev_sims)
            return CallVerdict(tie.verdict, tie.ev_delta, tie.refined_sims, tie.marginal, self.best_ev)
        loss = self.best_ev - self.option_evs[choice]
        return CallVerdict(
            quiz.verdict_for_delta(loss, self.scheme), loss, self.best_ev_sims,
            quiz.threshold_gap(loss, self.scheme) < quiz.scaled_threshold(quiz.MARGINAL_BAND, self.scheme),
            self.best_ev,
        )


@dataclass(frozen=True)
class KongVerdict(quiz.Verdict):
    """A kong choice's shared verdict plus its final-budget best EV."""

    best_ev: float


@dataclass(frozen=True)
class KongEvaluation:
    """EV of declaring each offered kong versus not konging.

    ``pass_ev`` and ``option_evs`` are refined shared-CRN estimates. The best
    action and the chosen action are refined through :func:`quiz.resolve_adaptive`
    exactly like call grading. A declared kong is valued as the one-step
    expectation over its dead-wall replacement tile, followed by the best
    post-kong discard EV. A replacement that completes the hand settles as a
    self-draw (槓上開花 for 暗槓/加槓), and an added kong first pays its risk of
    being robbed (搶槓). Later kongs are still not modelled.
    """

    pass_ev: float
    option_evs: tuple[float, ...]
    best_index: int | None
    best_ev: float
    best_ev_sims: int
    decision: "TrainerKongDecision" = field(compare=False, repr=False)
    base_seed: int = 0
    scheme: ScoringScheme = DEFAULT_SCHEME
    analysis: AnalysisContext = field(default=DEFAULT_ANALYSIS_CONTEXT, compare=False, repr=False)

    action_estimates: tuple[EVRankEntry | None, ...] = field(default=(), compare=False, repr=False)

    @property
    def indistinguishable_indices(self) -> tuple[int | None, ...]:
        return _option_uncertainty(self)[0]

    @property
    def ranking_state(self) -> str:
        return _option_uncertainty(self)[1]

    @property
    def ranking_uncertain(self) -> bool:
        return self.ranking_state != "clear"

    def _action_ev(self, choice: int | None, sims: int) -> float:
        if choice is None:
            return _kong_pass_ev(
                self.decision, self.base_seed, sims, self.scheme,
                self.analysis.calibration.calibration,
                self.analysis.calibration.opponent_shanten,
            )
        return _kong_option_ev(
            self.decision, self.decision.options[choice], self.base_seed, sims,
            self.scheme, self.analysis.calibration.calibration,
            self.analysis.calibration.opponent_shanten,
        )

    def _action_shanten(self, choice: int | None) -> int:
        return self.decision.position.shanten if choice is None else self.decision.options[choice].post_shanten

    def verdict_for(self, choice: int | None) -> KongVerdict:
        """Grade kong/skip with the shared adaptive CRN budget."""
        if choice == self.best_index:
            tie = quiz.Verdict.exact_tie(self.best_ev_sims)
            return KongVerdict(tie.verdict, tie.ev_delta, tie.refined_sims, tie.marginal, self.best_ev)

        def estimate(sims: int) -> tuple[float, float]:
            best_ev = self.best_ev if sims == self.best_ev_sims else self._action_ev(self.best_index, sims)
            return best_ev - (
                (self.pass_ev if choice is None else self.option_evs[choice])
                if sims == self.best_ev_sims else self._action_ev(choice, sims)
            ), best_ev

        gate_shanten = max(self._action_shanten(self.best_index), self._action_shanten(choice))
        outcome, best_ev = quiz.resolve_adaptive(estimate, gate_shanten, self.scheme)
        return KongVerdict(outcome.verdict, outcome.ev_delta, outcome.refined_sims, outcome.marginal, best_ev)


@dataclass(frozen=True)
class TrainerOutcome:
    """Terminal state of a trainer game, from the human seat's perspective."""

    outcome: str  # "tsumo", "ron", or "draw"
    human_won: bool
    human_dealt_in: bool
    winner: int | None
    discarder: int | None
    point_delta: int  # human seat's signed value-unit change
    turns: int
    dealer_streak_in: int = 0  # 連莊 count that applied to this hand
    # What the NEXT hand should use. The engine never moves the dealer off seat
    # 0; when the dealer loses dealership we instead rotate the human's seat, so
    # the player experiences sitting downstream/across/upstream of the dealer.
    next_dealer_streak: int = 0
    next_human_seat: int = 0
    robbed_kong: bool = False
    migi_declared: bool = False
    winner_hand: tuple[int, ...] | None = None  # concealed counts, including winning tile
    winning_tile: int | None = None
    winner_melds: tuple[MeldLike, ...] = ()
    winner_kongs: tuple[KongLike, ...] = ()
    score: ScoreResult | None = None
    winner_value: int | None = None

    @property
    def headline(self) -> str:
        if self.outcome == "draw":
            return "流局"
        if self.human_won:
            return "自摸胡牌！" if self.outcome == "tsumo" else "胡牌！"
        if self.human_dealt_in:
            # On a robbed kong the kong maker is the discarder, so this is
            # only the human's own kong, never another player's.
            return "被搶槓…" if self.robbed_kong else "放槍了…"
        who = "自摸" if self.outcome == "tsumo" else "被別家胡"
        return f"對手{who}（座位 {self.winner}）"


def _ron_winners(
    current: int,
    tile: int,
    players: list[Player],
    rules: RulesConfig = DEFAULT_RULES,
    blocked: frozenset[int] = frozenset(),
) -> tuple[int, ...]:
    """Seats that win on ``tile`` (including the human), under ``rules``.

    ``blocked`` seats may not ron this tile (過水).
    """
    def can_win(index: int) -> bool:
        if index in blocked:
            return False
        hand = players[index].hand
        completed = tuple(hand[:tile] + [hand[tile] + 1] + hand[tile + 1:])
        return _cached_shanten(completed, _declared(players[index])) == -1

    return resolve_ron_claims(current, can_win, rules)


def _outcome(outcome: str, winner: int | None, discarder: int | None,
             human_seat: int, deltas: tuple[int, int, int, int], turns: int,
             dealer_streak: int = 0, robbed_kong: bool = False,
             rules: RulesConfig = DEFAULT_RULES,
             winners: tuple[int, ...] = (),
             migi_declared: bool = False,
             winning_player: Player | None = None,
             winning_hand: tuple[int, ...] | None = None,
             winning_tile: int | None = None,
             scheme: ScoringScheme = DEFAULT_SCHEME,
             kong_bloom: bool = False,
             wall_remaining: int | None = None,
             first_draw: bool = False) -> TrainerOutcome:
    score = None
    if winning_player is not None:
        assert winner is not None and winning_hand is not None and winning_tile is not None
        # Retrieve the same cached ScoreResult used by settlement, with its
        # exact context; the displayed value excludes bilateral payment premiums.
        score = _cached_score_hand(
            winning_hand, tuple(winning_player.melds),
            WinContext(
                winning_tile=winning_tile,
                self_draw=outcome == "tsumo",
                round_wind=27,
                seat_wind=27 + (winner - DEALER_SEAT) % 4,
                dealer=winner == DEALER_SEAT,
                dealer_streak=dealer_streak if winner == DEALER_SEAT else 0,
                migi_declared=winning_player.declared,
                kong_bloom=kong_bloom,
                robbed_kong=robbed_kong,
                last_tile=wall_remaining == 0 and not robbed_kong,
                heavenly=first_draw and winner == DEALER_SEAT,
                earthly=first_draw and winner != DEALER_SEAT,
                rules=rules,
            ),
            tuple(winning_player.kongs),
        )
    # 流局連莊: the dealer (seat 0) keeps dealership and the streak grows on a
    # draw or a dealer win; otherwise dealership passes to the dealer's 下家
    # (seat 1, next in turn order). The new dealer is renumbered seat 0, so
    # every seat index, the human's included, drops by one; the streak resets.
    terminal_winners = winners or (() if winner is None else (winner,))
    dealer_keeps = (
        outcome == "draw" and rules.dealer_continues_on_draw
    ) or (
        DEALER_SEAT in terminal_winners and rules.dealer_continues_on_win
    )
    return TrainerOutcome(
        outcome=outcome,
        human_won=human_seat in terminal_winners,
        human_dealt_in=outcome == "ron" and discarder == human_seat,
        winner=winner,
        discarder=discarder,
        point_delta=deltas[human_seat],
        turns=turns,
        dealer_streak_in=dealer_streak,
        next_dealer_streak=dealer_streak + 1 if dealer_keeps else 0,
        next_human_seat=human_seat if dealer_keeps else (human_seat - 1) % 4,
        robbed_kong=robbed_kong,
        migi_declared=migi_declared,
        winner_hand=winning_hand,
        winning_tile=winning_tile,
        winner_melds=tuple(winning_player.melds) if winning_player is not None else (),
        winner_kongs=tuple(winning_player.kongs) if winning_player is not None else (),
        score=score,
        winner_value=score.value_in(scheme) if score is not None else None,
    )


def _human_call_options(
    player: Player,
    tile: int,
    is_next_seat: bool,
    can_kong: bool = True,
) -> tuple[CallOption, ...]:
    """All rule-legal discard calls, ordered 大明槓 then pon then chi."""
    options: list[CallOption] = []
    if can_kong and player.hand[tile] == 3:
        options.append(CallOption("kong", (tile, tile, tile, tile), (tile, tile, tile)))
    for removed, meld in _legal_call_options(player, tile, chi=False):
        options.append(CallOption("pon", meld, removed))
    if is_next_seat:
        for removed, meld in _legal_call_options(player, tile, chi=True):
            options.append(CallOption("chi", meld, removed))
    return tuple(options)


def _trainer_position(
    player_index: int,
    drawn_tile: int | None,
    players: list[Player],
    wall_remaining: int,
    seed: int,
    migi_eligible: bool = False,
    opening_live_draw: bool = False,
) -> QuizPosition:
    """Build a trainer quiz view, preserving own kong visibility and type."""
    player = players[player_index]
    snapshot = _decision_snapshot(player_index, drawn_tile, players, wall_remaining)
    validation_melds = snapshot.melds + tuple(
        (tile, tile, tile) for tile, _ in map(kong_tiles, player.kongs)
    )
    position = _position_from(replace(snapshot, melds=validation_melds), seed)
    return replace(
        position,
        own_melds=tuple(player.melds),
        own_kongs=tuple(player.kongs),
        shanten=_cached_shanten(tuple(player.hand), _declared(player)),
        migi_declared=player.declared,
        migi_eligible=migi_eligible,
        opening_live_draw=opening_live_draw,
    )


def _score_template(
    position: QuizPosition,
    melds: tuple[MeldLike, ...] | None = None,
    kongs: tuple[KongLike, ...] | None = None,
) -> WinValueContext:
    """Trainer scoring state shared by discard, call, and kong EV branches."""
    template = quiz._score_template(position)
    return replace(
        template,
        melds=position.own_melds if melds is None else melds,
        kongs=position.own_kongs if kongs is None else kongs,
    )


def _declaration_advice(position: QuizPosition, scheme: ScoringScheme = DEFAULT_SCHEME):
    """Value the declaration that the trainer will apply to this tenpai state."""
    return declaration_ev(
        position.hand,
        position.public_counts,
        position.draws_remaining,
        _score_template(position),
        seed=_evaluation_seed(position),
        opponents=tuple(opponent.view() for opponent in position.opponents),
        scheme=scheme,
        own_river=position.own_river,
    )


def _human_kong_options(player: Player) -> tuple[KongOption, ...]:
    """Enumerate every rule-legal self-draw 暗槓 or 加槓."""
    options: list[KongOption] = []
    for tile in range(34):
        if player.hand[tile] == 4:
            post = list(player.hand)
            post[tile] -= 4
            options.append(KongOption("concealed", tile, _cached_shanten(tuple(post), _declared(player) + 1)))
    for meld in player.melds:
        tile, second, third = meld_tiles(meld)
        if tile == second == third and player.hand[tile] >= 1:
            post = list(player.hand)
            post[tile] -= 1
            options.append(KongOption("added", tile, _cached_shanten(tuple(post), _declared(player))))
    return tuple(options)


def _apply_call(
    player: Player,
    discarder: Player,
    option: CallOption,
    declared_meld: DeclaredMeld | None = None,
) -> None:
    """Apply a selected pon/chi; 大明槓 uses ``_apply_big_kong`` instead."""
    assert option.kind in ("pon", "chi")
    discarder.river.pop()
    for consumed in option.consumed:
        player.hand[consumed] -= 1
    player.melds.append(
        DeclaredMeld(option.meld) if declared_meld is None else declared_meld
    )


def _post_call(
    position: QuizPosition, option: CallOption,
) -> tuple[tuple[int, ...], tuple[MeldLike, ...], tuple[int, ...]]:
    """The concealed hand, meld set, and public counts after declaring a pon/chi.

    The two hand tiles that join the meld become public. Leaving them out of
    the public counts would let the world sampler deal those copies again.
    """
    assert option.kind in ("pon", "chi")
    post = list(position.hand)
    public = list(position.public_counts)
    # The claimed discard is already public in the discarder's river.
    for consumed in option.consumed:
        post[consumed] -= 1
        public[consumed] += 1
    return tuple(post), position.own_melds + (option.meld,), tuple(public)


def _pass_estimate(
    decision: TrainerCallDecision,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> EVRankEntry:
    """Signed net payment of declining the call and keeping the concealed hand.

    Passing owes no discard this turn, so it cannot be priced as a discard EV.
    It is still resolved through the same coherent four-seat terminals as every
    call option — the comparison in :func:`evaluate_call` is only meaningful
    because both sides are mean signed payment on one scale.
    """
    position = decision.position
    return evaluate_pass(
        position.hand,
        [opponent.view() for opponent in position.opponents],
        position.public_counts,
        len(position.own_melds) + len(position.own_kongs),
        position.draws_remaining,
        sims,
        base_seed,
        replace(_score_template(position), opening_live_draw=False),
        calibration=calibration, opponent_shanten=opponent_shanten,
        scheme=scheme,
        next_seat=(decision.discarder + 1) % 4,
    )


def _pass_ev(
    decision: TrainerCallDecision,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> float:
    return _pass_estimate(decision, base_seed, sims, scheme, calibration, opponent_shanten).net_ev


def _refine_pass(
    decision: TrainerCallDecision,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> float:
    """Re-estimate the pass action at ``sims`` under the shared CRN seed."""
    return _pass_ev(decision, base_seed, sims, scheme, calibration, opponent_shanten)


def _option_rank(
    decision: TrainerCallDecision,
    option: CallOption,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> tuple[float, int | None]:
    """Cheap best post-call discard EV of a pon or chi, and its tile."""
    position = decision.position
    post, melds, public = _post_call(position, option)
    ranked = ev_rank(
        post, [opponent.view() for opponent in position.opponents], public,
        len(melds) + len(position.own_kongs), position.draws_remaining, sims, base_seed,
        replace(_score_template(position, melds), opening_live_draw=False), calibration=calibration, top_k=EV_TOP_K,
        opponent_shanten=opponent_shanten,
        scheme=scheme,
    )
    playable = [entry for entry in ranked if not entry.is_fold]
    if not playable:
        return 0.0, None
    best = max(playable, key=lambda entry: entry.net_ev)
    return best.net_ev, best.discard


def _refine_option(
    decision: TrainerCallDecision,
    option: CallOption,
    discard: int | None,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> float:
    """Re-estimate declaring ``option`` at ``sims`` by re-scoring just its
    cheap-best post-call discard — the single deciding candidate, exactly as the
    discard grader refines one tile rather than re-ranking the whole set."""
    if option.kind == "kong":
        return _open_kong_estimate(
            decision, option, base_seed, sims, scheme, calibration, opponent_shanten,
        )[0]
    if discard is None:
        return 0.0
    return _refine_call_discard(
        decision, option, discard, base_seed, sims, scheme, calibration, opponent_shanten,
    ).net_ev


def _refine_call_discard(
    decision: TrainerCallDecision,
    option: CallOption,
    discard: int,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> EVRankEntry:
    position = decision.position
    post, melds, public = _post_call(position, option)
    return evaluate_discard(
        post, discard, [opponent.view() for opponent in position.opponents],
        public, len(melds) + len(position.own_kongs), position.draws_remaining,
        sims, base_seed, replace(_score_template(position, melds), opening_live_draw=False),
        calibration=calibration, opponent_shanten=opponent_shanten,
        scheme=scheme,
    )


def _best_discard_ev(
    position: QuizPosition,
    hand: tuple[int, ...],
    melds: tuple[MeldLike, ...],
    kongs: tuple[KongLike, ...],
    public_counts: tuple[int, ...],
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
    opening_live_draw: bool | None = None,
) -> float:
    """Best non-fold discard EV for one post-draw hand under the shared seed."""
    template = _score_template(position, melds, kongs)
    if opening_live_draw is not None:
        template = replace(template, opening_live_draw=opening_live_draw)
    ranked = ev_rank(
        hand, [opponent.view() for opponent in position.opponents], public_counts,
        len(melds) + len(kongs), position.draws_remaining, sims, base_seed,
        template, calibration=calibration, top_k=EV_TOP_K,
        opponent_shanten=opponent_shanten,
        scheme=scheme,
    )
    playable = [entry.net_ev for entry in ranked if not entry.is_fold]
    return max(playable, default=0.0)


def _open_kong_estimate(
    decision: TrainerCallDecision,
    option: CallOption,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> tuple[float, float]:
    """The mean payment of one legal 大明槓, and its standard error.

    A 大明槓 is a pon plus a drawn tile, so the trials are dealt out over the
    replacement tiles by their unseen copies instead of ranking every discard
    after each of them. The discard is the one that leaves the lowest shanten,
    then the most improving copies. Choosing it by simulation costs most of the
    time, and a short simulation chose worse: over 36 offers it put the kong
    0.20 too low on average, this rule 0.05 too high, which is within the noise
    (docs/kong-methods.md on the branch proto/kong-methods).
    """
    position = decision.position
    tile = option.meld[0]
    hand = list(position.hand)
    hand[tile] -= 3
    public = list(position.public_counts)
    public[tile] += 3  # the discarded fourth copy is already public
    kongs = position.own_kongs + ((tile, False),)
    declared = len(position.own_melds) + len(kongs)
    views = [opponent.view() for opponent in position.opponents]
    draws = list(_replacements(
        position, tuple(hand), position.own_melds, kongs, tuple(public), scheme, kong_bloom=False,
    ))
    total = sum(copies for copies, *_ in draws)
    if not total:
        return 0.0, 0.0

    def play_on(index: int) -> SampleMoments:
        copies, settled, after, drawn = draws[index]
        if settled is not None:
            return SampleMoments.from_values((settled,) * 2)
        return SampleMoments.from_values(evaluate_discard(
            drawn, discard_analysis(drawn, declared, public)[0].discard, views, tuple(public),
            declared, after.draws_remaining, max(2, round(sims * copies / total)),
            base_seed + 1 + index,  # its own worlds, so the tiles' errors are independent
            replace(_score_template(after, position.own_melds, kongs), opening_live_draw=False),
            calibration=calibration, opponent_shanten=opponent_shanten, scheme=scheme,
        ).trial_values)

    # Whole tiles go to the workers: one tile's trials are a small batch.
    played = rollout_parallel.run_calls(
        [partial(play_on, index) for index in range(len(draws))], min_parallel=2,
    )
    weights = [copies / total for copies, *_ in draws]
    return (
        sum(weight * moments.mean for weight, moments in zip(weights, played)),
        hypot(*(weight * moments.standard_error for weight, moments in zip(weights, played))),
    )


def _replacements(
    position: QuizPosition,
    hand: tuple[int, ...],
    melds: tuple[MeldLike, ...],
    kongs: tuple[KongLike, ...],
    public_counts: tuple[int, ...],
    scheme: ScoringScheme,
    *,
    kong_bloom: bool,
):
    """Yield every replacement tile of a kong that stands: its unseen copies, its
    payment if it completes the hand (else None), the position the hand goes on
    from, and the hand holding it.

    A replacement that completes the hand settles at once, as in
    :func:`play_trainer`; every other one goes on to its best discard, played
    into a live wall that the kong's backfill has shortened (一槓一). A kong
    with no live tile left to backfill ends the hand as a draw: no tile.
    """
    if position.wall_remaining < KONG_DEAD_WALL_BACKFILL_TILES:
        return
    wall_remaining = position.wall_remaining - KONG_DEAD_WALL_BACKFILL_TILES
    after = replace(
        position, wall_remaining=wall_remaining,
        draws_remaining=min(
            position.draws_remaining, remaining_draws(hand, wall_remaining=wall_remaining),
        ),
    )
    winners = [Player("attack") for _ in range(4)]
    winners[position.seat].melds = list(melds)
    winners[position.seat].kongs = list(kongs)
    for tile in range(34):
        copies = max(0, 4 - hand[tile] - public_counts[tile])
        if not copies:
            continue
        drawn = list(hand)
        drawn[tile] += 1
        post = tuple(drawn)
        settled = None
        if _cached_shanten(post, len(melds) + len(kongs)) == -1:
            deltas, _ = _settlement(
                "tsumo", position.seat, None, winners, post, tile,
                position.dealer_streak, scheme, kong_bloom=kong_bloom,
                # As in play_trainer, only an own-draw kong can be 海底 as well.
                wall_remaining=wall_remaining if kong_bloom else None,
            )
            settled = deltas[position.seat]
        yield copies, settled, after, post


def _replacement_draw_ev(
    position: QuizPosition,
    hand: tuple[int, ...],
    melds: tuple[MeldLike, ...],
    kongs: tuple[KongLike, ...],
    public_counts: tuple[int, ...],
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
    *,
    kong_bloom: bool,
) -> float:
    """Mean payment over the replacement tile of a kong that stands."""
    expected, total = 0.0, 0
    for copies, settled, after, post in _replacements(
        position, hand, melds, kongs, public_counts, scheme, kong_bloom=kong_bloom,
    ):
        total += copies
        expected += copies * (settled if settled is not None else _best_discard_ev(
            after, post, melds, kongs, public_counts, base_seed, sims,
            scheme, calibration, opponent_shanten, opening_live_draw=False,
        ))
    return expected / total if total else 0.0


def _post_kong_state(
    position: QuizPosition, option: KongOption,
) -> tuple[
    tuple[int, ...],
    tuple[MeldLike, ...],
    tuple[KongLike, ...],
    tuple[int, ...],
]:
    """Return concealed tiles, melds, typed kongs, and public counts after a kong."""
    hand = list(position.hand)
    public = list(position.public_counts)
    melds = position.own_melds
    if option.kind == "concealed":
        hand[option.tile] -= 4
        public[option.tile] += 4
        kongs = position.own_kongs + ((option.tile, True),)
    else:
        hand[option.tile] -= 1
        public[option.tile] += 1
        melds_list = list(melds)
        pon = (option.tile, option.tile, option.tile)
        for index, meld in enumerate(melds_list):
            if meld_tiles(meld) == pon:
                del melds_list[index]
                break
        else:
            raise ValueError(f"{pon!r} is not in position melds")
        melds = tuple(melds_list)
        kongs = position.own_kongs + ((option.tile, False),)
    return tuple(hand), melds, kongs, tuple(public)


def _kong_pass_ev(
    decision: TrainerKongDecision,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> float:
    """EV of declining a kong and taking the ordinary current-hand discard."""
    position = decision.position
    return _best_discard_ev(
        position, position.hand, position.own_melds, position.own_kongs,
        position.public_counts, base_seed, sims, scheme, calibration, opponent_shanten,
    )


def _kong_option_ev(
    decision: TrainerKongDecision,
    option: KongOption,
    base_seed: int,
    sims: int,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    calibration: Calibration | None = None,
    opponent_shanten: OpponentShanten | None | Literal["default"] = "default",
) -> float:
    """One-step replacement-draw expectation for declaring ``option``.

    The replacement distribution uses all currently unseen tile copies. This is
    an observable-state approximation: the dead wall itself is hidden, as are
    opponents' concealed hands. An added kong may first be robbed (搶槓).
    """
    position = decision.position
    hand, melds, kongs, public = _post_kong_state(position, option)
    robbed, payment = 0.0, 0.0
    if option.kind == "added":
        robbed, payment = robbed_kong_risk(
            hand, option.tile, [opponent.view() for opponent in position.opponents],
            public, position.draws_remaining, base_seed, sims,
            position.dealer_streak, _score_template(position),
            calibration, scheme, opponent_shanten=opponent_shanten,
        )
    return payment + (1.0 - robbed) * _replacement_draw_ev(
        position, hand, melds, kongs, public, base_seed, sims,
        scheme, calibration, opponent_shanten, kong_bloom=True,
    )


def evaluate_call(
    decision: TrainerCallDecision,
    seed: int | None = None,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    analysis: AnalysisContext | None = None,
    sims: int | None = None,
) -> CallEvaluation:
    """EV of each pon, chi and of passing, under shared random numbers.

    EV_SIMS selects each option's post-call discard. All actions are then
    estimated at ``sims`` (REFINE_SIMS) under the same seed for display and
    selection. Grading reuses those estimates before optionally escalating the
    pair. An offered 大明槓 is left out: it costs far more than the rest, and in
    43 offers measured at a high budget it was never clearly the best answer.

    Approximations (documented, Phase 2a): pon/chi opens the hand (loses 門清
    and the migi option) and lets the player act now; its value is the best
    post-call discard EV via ``ev_rank``. Passing keeps the
    concealed hand and owes no discard this turn, so it is resolved by
    ``evaluate_pass`` through the same terminals with no opening discard —
    every action on this screen is therefore mean signed payment. Tempo is
    still not modelled.
    """
    context = quiz._analysis_context(scheme, analysis)
    scheme = context.game.scheme
    calibration = context.calibration.calibration
    opponent_shanten = context.calibration.opponent_shanten
    base_seed = _evaluation_seed(decision.position) if seed is None else seed
    sims = quiz.REFINE_SIMS if sims is None else sims

    option_best_discards = tuple(
        None if option.kind == "kong"
        else _option_rank(decision, option, base_seed, quiz.EV_SIMS, scheme, calibration, opponent_shanten)[1]
        for option in decision.options
    )
    pass_estimate = _pass_estimate(decision, base_seed, sims, scheme, calibration, opponent_shanten)
    estimates = tuple(
        _refine_call_discard(decision, option, discard, base_seed, sims, scheme, calibration, opponent_shanten)
        if discard is not None else None
        for option, discard in zip(decision.options, option_best_discards)
    )
    pass_ev = pass_estimate.net_ev
    option_evs = tuple(
        None if option.kind == "kong" else estimate.net_ev if estimate is not None else _refine_option(
            decision, option, discard, base_seed, sims, scheme, calibration, opponent_shanten,
        )
        for option, discard, estimate in zip(decision.options, option_best_discards, estimates)
    )
    best_option_ev = max((ev for ev in option_evs if ev is not None), default=float("-inf"))
    best_index = option_evs.index(best_option_ev) if best_option_ev > pass_ev else None
    best_ev = pass_ev if best_index is None else option_evs[best_index]
    return CallEvaluation(
        pass_ev, option_evs, best_index, best_ev, sims,
        decision, base_seed, option_best_discards, scheme, context,
        (pass_estimate, *estimates),
    )


def evaluate_open_kong(
    decision: TrainerCallDecision,
    choice: int,
    seed: int | None = None,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    analysis: AnalysisContext | None = None,
) -> OpenKongEvaluation | None:
    """Compare a 大明槓 the player took with the best other answer.

    None when the two cannot be told apart: that kong is not graded.
    """
    others = evaluate_call(decision, seed, scheme, analysis, OPEN_KONG_OTHER_SIMS)
    best = others.action_estimates[0 if others.best_index is None else others.best_index + 1]
    if best is None:
        return None
    tables = others.analysis.calibration
    kong_ev, kong_error = _open_kong_estimate(
        decision, decision.options[choice], others.base_seed, OPEN_KONG_SIMS,
        others.scheme, tables.calibration, tables.opponent_shanten,
    )
    # Trials that share an opponents' deal are not independent.
    best_error = ClusteredSampleMoments.from_clustered_values(
        best.trial_values, best.trial_strata,
    ).standard_error
    if abs(kong_ev - others.best_ev) <= OPEN_KONG_Z * hypot(kong_error, best_error):
        return None
    option_evs = tuple(
        kong_ev if index == choice else ev for index, ev in enumerate(others.option_evs)
    )
    won = kong_ev > others.best_ev
    return OpenKongEvaluation(
        others.pass_ev, option_evs, choice if won else others.best_index,
        kong_ev if won else others.best_ev, others.best_ev_sims,
        decision, others.base_seed, others.option_best_discards, others.scheme, others.analysis,
        others.action_estimates,
    )


def evaluate_kong(
    decision: TrainerKongDecision,
    seed: int | None = None,
    scheme: ScoringScheme = DEFAULT_SCHEME,
    analysis: AnalysisContext | None = None,
) -> KongEvaluation:
    """EV-grade each legal kong against declining it, under shared CRN.

    The non-kong action uses the ordinary best discard EV from the current
    concealed hand. Each kong action removes its tiles, treats the kong as one
    declared set, and averages over one unseen replacement tile: a winning tile
    settles as 槓上開花, any other takes its best discard EV. An added kong also
    pays its risk of being robbed. Later kongs are not modelled.
    """
    context = quiz._analysis_context(scheme, analysis)
    scheme = context.game.scheme
    calibration = context.calibration.calibration
    opponent_shanten = context.calibration.opponent_shanten
    base_seed = _evaluation_seed(decision.position) if seed is None else seed
    pass_ev = _kong_pass_ev(decision, base_seed, quiz.REFINE_SIMS, scheme, calibration, opponent_shanten)
    option_evs = tuple(
        _kong_option_ev(decision, option, base_seed, quiz.REFINE_SIMS, scheme, calibration, opponent_shanten)
        for option in decision.options
    )
    best_option_ev = max(option_evs, default=float("-inf"))
    best_index = option_evs.index(best_option_ev) if best_option_ev > pass_ev else None
    best_ev = pass_ev if best_index is None else option_evs[best_index]

    return KongEvaluation(
        pass_ev, option_evs, best_index, best_ev, quiz.REFINE_SIMS,
        decision, base_seed, scheme, context,
    )


def _option_uncertainty(evaluation: CallEvaluation | KongEvaluation) -> tuple[tuple[int | None, ...], str]:
    """Reuse discard paired-gap uncertainty; missing trial paths stay uncertain."""
    indices = (None, *range(len(evaluation.option_evs)))
    estimates = evaluation.action_estimates
    best_slot = indices.index(evaluation.best_index)
    unresolved = []
    state = "clear"
    for slot, index in enumerate(indices):
        if slot == best_slot or (index is not None and evaluation.option_evs[index] is None):
            continue
        gap = (
            paired_delta_moments(estimates[best_slot], estimates[slot])
            if estimates and estimates[best_slot] is not None and estimates[slot] is not None
            else SampleMoments(post_selection=True)
        )
        wording = gap.payload(quiz.scaled_threshold(quiz.EV_EFFECT_SIZE_MIN, evaluation.scheme))["wording"]
        if wording != "clear":
            unresolved.append(index)
            if wording == "uncertain" or state == "clear":
                state = wording
    return ((evaluation.best_index, *unresolved) if unresolved else (), state)


def play_trainer(
    seed: int,
    human_seat: int = 0,
    policies: tuple[str, str, str, str] = ("attack", "cautious", "attack", "cautious"),
    dealer_streak: int = 0,
    analysis: AnalysisContext = DEFAULT_ANALYSIS_CONTEXT,
    rules: RulesConfig = DEFAULT_RULES,
):
    """Generator: yields a discard or call decision at each human choice point.

    ``dealer_streak`` is the table's 連莊 count (the dealer is always seat 0); it
    raises the dealer's win value and, via the opponent views, the cost of
    dealing into the dealer. The terminal :class:`TrainerOutcome` reports the
    streak and the next hand's streak/human seat (see :func:`_outcome`).

    Yields :class:`TrainerDecision` (a discard; send back a tile index),
    :class:`TrainerWinDecision` (a ron the human may take; send True or False),
    :class:`TrainerKongDecision` (a legal self-draw 暗槓/加槓; send an option
    index, or None/-1 to skip), or :class:`TrainerCallDecision` (a
    大明槓/pon/chi you may declare on an opponent's discard; send an option
    index, or None/-1 to pass).

    Protocol::

        gen = play_trainer(seed)
        item = next(gen)
        while not isinstance(item, TrainerOutcome):
            if isinstance(item, TrainerDecision):
                item = gen.send(chosen_tile)     # tile index in hand
            elif isinstance(item, TrainerWinDecision):
                item = gen.send(take_win)        # True to ron, False to pass
            else:                                # TrainerKongDecision / TrainerCallDecision
                item = gen.send(option_index)    # int to call, None to pass
    """
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    if human_seat not in range(4):
        raise ValueError("human_seat must be 0-3")
    if not isinstance(dealer_streak, int) or isinstance(dealer_streak, bool) or dealer_streak < 0:
        raise ValueError("dealer_streak must be a non-negative integer")
    scheme = analysis.game.scheme

    rng = Random(seed)
    tiles = [tile for tile in range(34) for _ in range(4)]
    rng.shuffle(tiles)
    players = [Player(policy) for policy in policies]
    players[DEALER_SEAT].dealer_streak = dealer_streak
    for _ in range(16):
        for player in players:
            player.hand[tiles.pop()] += 1
    dead = [tiles.pop() for _ in range(FLOWERLESS_DEAD_WALL_TILES)]  # noqa: F841 - dead wall, kept out of play
    wall = tiles
    current = 0
    needs_draw = True
    pending_drawn_tile: int | None = None
    any_call = False
    actions = 0
    public_capture = TrainerPublicCapture()
    # 過水: tiles the human passed a ron on since their own last discard.
    passed_wins: set[int] = set()

    while True:
        actions += 1
        assert actions < 1000, "trainer game did not terminate"
        player = players[current]
        drawn_tile = pending_drawn_tile
        pending_drawn_tile = None
        live_draw = False

        if needs_draw:
            if not wall:
                deltas, _ = _settlement(
                    "draw", None, None, players, None, None, dealer_streak, scheme,
                )
                yield _outcome(
                    "draw", None, None, human_seat, deltas, actions,
                    dealer_streak, rules=rules,
                    migi_declared=players[human_seat].declared,
                )
                return
            drawn_tile = wall.pop()
            live_draw = True
            player.hand[drawn_tile] += 1
            if _cached_shanten(tuple(player.hand), _declared(player)) == -1:
                winning_hand = tuple(player.hand)
                first_draw = _is_first_draw(players, current)
                deltas, _ = _settlement(
                    "tsumo", current, None, players, winning_hand, drawn_tile,
                    dealer_streak, scheme,
                    wall_remaining=len(wall), rules=rules, first_draw=first_draw,
                )
                yield _outcome(
                    "tsumo", current, None, human_seat, deltas, actions,
                    dealer_streak, rules=rules, winning_player=player,
                    winning_hand=winning_hand, winning_tile=drawn_tile, scheme=scheme,
                    wall_remaining=len(wall), first_draw=first_draw,
                    migi_declared=players[human_seat].declared,
                )
                return

        if drawn_tile is not None and current == human_seat and not player.declared and dead:
            position = _trainer_position(
                current, drawn_tile, players, len(wall), seed,
                opening_live_draw=live_draw,
            )
            options = _human_kong_options(player)
            if options:
                choice = yield TrainerKongDecision(position, options, public_capture.snapshot())
                if choice is None or choice == -1:
                    pass
                elif isinstance(choice, int) and not isinstance(choice, bool) and 0 <= choice < len(options):
                    option = options[choice]
                    if option.kind == "added":
                        robbers = _robbing_winners(
                            players, current, option.tile, rules,
                        )
                        if robbers:
                            winning_hands = {}
                            for robber in robbers:
                                robbed_hand = list(players[robber].hand)
                                robbed_hand[option.tile] += 1
                                winning_hands[robber] = tuple(robbed_hand)
                            deltas, _ = _settle_ron_winners(
                                robbers,
                                current,
                                players,
                                winning_hands,
                                option.tile,
                                dealer_streak,
                                scheme,
                                robbed_kong=True,
                                rules=rules,
                            )
                            robber = robbers[0]
                            yield _outcome(
                                "ron", robber, current, human_seat, deltas, actions,
                                dealer_streak, robbed_kong=True, rules=rules,
                                winners=robbers, winning_player=players[robber],
                                winning_hand=winning_hands[robber],
                                winning_tile=option.tile, scheme=scheme,
                                migi_declared=players[human_seat].declared,
                            )
                            return
                    if not wall:
                        # House rule (owner, 2026-11-27): a kong after the last live draw
                        # has nothing to backfill, so the hand ends as 流局.
                        deltas, _ = _settlement(
                            "draw", None, None, players, None, None, dealer_streak, scheme,
                        )
                        yield _outcome(
                            "draw", None, None, human_seat, deltas, actions,
                            dealer_streak, rules=rules,
                            migi_declared=players[human_seat].declared,
                        )
                        return
                    # The backfill may take the last live tile; then the bloom is also 海底.
                    bloom_wall = len(wall) - KONG_DEAD_WALL_BACKFILL_TILES
                    drawn_tile = _declare_kong(player, option.tile, option.kind == "concealed", dead, wall)
                    live_draw = False
                    if _cached_shanten(tuple(player.hand), _declared(player)) == -1:
                        winning_hand = tuple(player.hand)
                        deltas, _ = _settlement(
                            "tsumo", current, None, players, winning_hand, drawn_tile,
                            dealer_streak, scheme, kong_bloom=True,
                            wall_remaining=bloom_wall, rules=rules,
                        )
                        yield _outcome(
                            "tsumo", current, None, human_seat, deltas, actions,
                            dealer_streak, rules=rules, winning_player=player,
                            winning_hand=winning_hand, winning_tile=drawn_tile,
                            scheme=scheme, kong_bloom=True, wall_remaining=bloom_wall,
                            migi_declared=players[human_seat].declared,
                        )
                        return
                else:
                    raise ValueError("sent kong choice must be an option index or None to skip")

        if current == human_seat and not player.declared:
            migi_eligible = not any_call and player.discards < 2 and _declared(player) == 0
            position = _trainer_position(
                current, drawn_tile, players, len(wall), seed,
                migi_eligible=migi_eligible,
                opening_live_draw=live_draw,
            )
            chosen = yield TrainerDecision(position, public_capture.snapshot())
            if not (isinstance(chosen, int) and not isinstance(chosen, bool) and 0 <= chosen < 34):
                raise ValueError("sent discard must be a tile index 0-33")
            if player.hand[chosen] <= 0:
                raise ValueError("sent discard is not in the hand")
            tile = chosen
        else:
            tile, _ = _choose_discard(current, drawn_tile, players, scheme, rules=rules)

        origin = "tsumogiri" if drawn_tile == tile else "tedashi"
        if current == human_seat:
            passed_wins.clear()
        player.hand[tile] -= 1
        turn = player.discards + 1
        true_tenpai = _cached_shanten(tuple(player.hand), _declared(player)) == 0
        player.river.append(RiverEntry(tile, origin))
        player.discards += 1
        if not any_call and not player.declared and turn <= 2 and true_tenpai and _declared(player) == 0:
            declared_position = _trainer_position(current, None, players, len(wall), seed)
            if _declaration_advice(declared_position, scheme).should_declare:
                player.declared_at = len(player.river) - 1

        public_capture.discard(current, tile, origin, player.discards, player.declared)

        blocked = frozenset({human_seat}) if tile in passed_wins else frozenset()
        winners = _ron_winners(current, tile, players, rules, blocked)
        if human_seat in winners and not players[human_seat].declared:
            # A migi-declared human plays automatically and always wins.
            position = _trainer_position(human_seat, tile, players, len(wall), seed)
            take = yield TrainerWinDecision(position, tile, current, public_capture.snapshot())
            if not isinstance(take, bool):
                raise ValueError("sent win choice must be True (胡) or False (過)")
            if not take:
                passed_wins.add(tile)
                winners = _ron_winners(current, tile, players, rules, blocked | {human_seat})
        if winners:
            winning_hands = {}
            for ron_winner in winners:
                winning_hand = list(players[ron_winner].hand)
                winning_hand[tile] += 1
                winning_hands[ron_winner] = tuple(winning_hand)
            deltas, _ = _settle_ron_winners(
                winners, current, players, winning_hands, tile,
                dealer_streak, scheme,
                wall_remaining=len(wall) if live_draw else None, rules=rules,
            )
            winner = winners[0]
            yield _outcome(
                "ron", winner, current, human_seat, deltas, actions,
                dealer_streak, rules=rules, winners=winners,
                migi_declared=players[human_seat].declared,
                winning_player=players[winner], winning_hand=winning_hands[winner],
                winning_tile=tile, scheme=scheme,
                wall_remaining=len(wall) if live_draw else None,
            )
            return

        # A call may be declared on this discard unless the discarder is a
        # migi-declared player. rules.claim_priority is 胡 > 槓 > 碰 > 吃;
        # same-kind pon ties use the closest downstream seat. Human candidates
        # use pure legality; opponents retain their existing bot policy.
        caller: int | None = None
        selected: tuple[tuple[int, int], tuple[int, int, int]] | None = None
        human_option: CallOption | None = None
        if not player.declared and len(wall) > DISCARD_CALL_CUTOFF_LIVE_TILES:
            is_next = (current + 1) % 4 == human_seat
            human_calls = _human_call_options(
                players[human_seat], tile, is_next, can_kong=bool(dead),
            )

            def priority(seats: set[int], human_kind: str | None = None) -> tuple[int, str] | None:
                for kind in rules.claim_priority:
                    if kind == "ron":
                        continue  # wins were resolved above
                    if kind == "kong":
                        if human_seat in seats and human_kind == "kong":
                            return human_seat, kind
                    elif kind == "pon":
                        for off in range(1, 4):
                            idx = (current + off) % 4
                            if idx not in seats:
                                continue
                            available = (
                                human_kind == kind
                                if idx == human_seat
                                else bool(_policy_call_options(players[idx], tile, chi=False))
                            )
                            if available:
                                return idx, kind
                    elif kind == "chi":
                        idx = (current + 1) % 4
                        if idx in seats:
                            available = (
                                human_kind == kind
                                if idx == human_seat
                                else bool(_policy_call_options(players[idx], tile, chi=True))
                            )
                            if available:
                                return idx, kind
                return None

            eligible = {s for s in range(4) if s != current and not players[s].declared}
            options = tuple(
                option for option in human_calls
                if priority(eligible, option.kind) == (human_seat, option.kind)
            )
            if options:
                position = _trainer_position(human_seat, tile, players, len(wall), seed)
                choice = yield TrainerCallDecision(position, tile, current, options, public_capture.snapshot())
                if choice is None or choice == -1:
                    top = priority(eligible - {human_seat})
                elif isinstance(choice, int) and not isinstance(choice, bool) and 0 <= choice < len(options):
                    human_option = options[choice]
                    top = None
                else:
                    raise ValueError("sent call choice must be an option index or None to pass")
            else:
                top = priority(eligible - {human_seat})
            if human_option is None and top is not None and top[0] != human_seat:
                idx, kind = top
                selected = _best_call(players[idx], tile, chi=(kind == "chi"))
                if selected:
                    caller = idx

        if human_option is not None:
            public_capture.claimed()
            if human_option.kind == "kong":
                declared_kong = DeclaredKong(
                    tile,
                    False,
                    called_from_seat=current,
                    called_from_discard_number=players[current].discards,
                )
                players[current].river.pop()
                replacement = _apply_big_kong(
                    players[human_seat], tile, dead, declared_kong, wall,
                )
                if _cached_shanten(
                    tuple(players[human_seat].hand), _declared(players[human_seat]),
                ) == -1:
                    winning_hand = tuple(players[human_seat].hand)
                    deltas, _ = _settlement(
                        "tsumo", human_seat, None, players, winning_hand,
                        replacement, dealer_streak, scheme,
                        rules=rules,
                    )
                    yield _outcome(
                        "tsumo", human_seat, None, human_seat, deltas, actions,
                        dealer_streak, rules=rules, winning_player=players[human_seat],
                        winning_hand=winning_hand, winning_tile=replacement, scheme=scheme,
                        migi_declared=players[human_seat].declared,
                    )
                    return
                pending_drawn_tile = replacement
            else:
                declared_meld = DeclaredMeld(
                    tiles=human_option.meld,
                    called_tile=tile,
                    called_from_seat=current,
                    called_from_discard_number=players[current].discards,
                )
                _apply_call(
                    players[human_seat], players[current], human_option,
                    declared_meld,
                )
            any_call = True
            current = human_seat
            needs_draw = False
        elif caller is not None and selected is not None:
            public_capture.claimed()
            removed, meld = selected
            declared_meld = DeclaredMeld(
                tiles=meld,
                called_tile=tile,
                called_from_seat=current,
                called_from_discard_number=players[current].discards,
            )
            players[current].river.pop()
            players[caller].hand[removed[0]] -= 1
            players[caller].hand[removed[1]] -= 1
            players[caller].melds.append(declared_meld)
            any_call = True
            current = caller
            needs_draw = False
        else:
            current = (current + 1) % 4
            needs_draw = True
